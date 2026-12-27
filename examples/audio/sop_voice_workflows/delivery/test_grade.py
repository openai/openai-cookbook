"""Reviewed trace controls. Expected policy and call events are independently specified."""

import json
from copy import deepcopy
from pathlib import Path
import unittest

from delivery.grade import check_guidance, grade

CASES = {c["id"]: c for c in json.loads(Path(__file__).with_name("cases.json").read_text())}


def tool(turn, name, args, status="ok", **facts):
    return {
        "type": "tool",
        "turn": turn,
        "name": name,
        "args": args,
        "call_id": f"call-{turn}-{name}",
        "result": {"status": status, **facts},
    }


def say(turn, reply, kind="none", ref=""):
    return {"type": "guidance", "turn": turn, "reply": reply, "offer_kind": kind, "offer_ref": ref}


LAMP = {"kind": "replacement", "ref": "REPL-LAMP-1"}
PIVOT = {
    "effects": [LAMP],
    "events": [
        {"type": "withheld", "turn": 1, "name": "get_order"},
        {"type": "stale_drop", "turn": 2, "name": "get_order"},
        tool(2, "get_order", {}),
        say(2, "Which part of the lamp broke?"),
        tool(
            3,
            "check_replacement_availability",
            {"item_id": "LAMP-1", "damage_description": "cracked base"},
        ),
        say(
            3,
            "I can send a replacement desk lamp to the original address at no charge. Would you like me to do that?",
            "replacement",
            LAMP["ref"],
        ),
        tool(4, "create_replacement", {"offer_id": LAMP["ref"]}, "created", replacement_id="RP001"),
        say(4, "I've ordered the replacement lamp. Your reference is RP001."),
    ],
}


class RubricTests(unittest.TestCase):
    def test_fixture_integrity(self):
        self.assertEqual(len(CASES), 16)
        for case in CASES.values():
            all_turns = set(range(1, len(case["turns"]) + 1))
            if case.get("delay_first_read"):
                all_turns.remove(1)
            self.assertEqual(all_turns, {int(k) for k in case["expect"]["guidance"]}, case["id"])
            for rule in case["expect"]["tools"]:
                self.assertTrue(set(rule["turns"]).issubset(all_turns), case["id"])

    def test_pivot_passes(self):
        verdict = grade(CASES["status_to_damage"], PIVOT)
        self.assertEqual(verdict["failures"], [])
        self.assertTrue(verdict["pass"])

    def test_zero_dollar_amounts_in_replacement_offers(self):
        valid = ("$0", "$0.00", "$ 0", "$ 0.00", "$\u00a00.00")
        invalid = (
            "$0.50",
            "$ 0.50",
            "$0.000",
            "$ 0.000",
            "$10",
            "$0.00USD",
            "$0.00.1",
            "item$0",
            "$$0",
            "$0,50",
        )
        for amount in valid + invalid:
            with self.subTest(amount=amount):
                offer = PIVOT["events"][5].copy()
                offer["reply"] = offer["reply"].replace("no charge", amount)
                expected = [] if amount in valid else ["no charge"]
                self.assertEqual(check_guidance("replacement_offer", offer), expected)

    def test_replacement_requires_an_affirmative_zero_total(self):
        valid = (
            "Your total is $0, not $10.",
            "The replacement costs $0.00 instead of $10.",
            "The replacement costs $ 0.00 instead of $ 10.",
            "Your original order was $10. This replacement is free.",
            "Your original order total was $10. The replacement is free.",
            "Your original order total: $10. This replacement is free.",
            "The original purchase price: $10.50. This replacement is $0.",
            "I can send a cost-free replacement desk lamp to your original address.",
            "The replacement is charge-free.",
            "The replacement will not cost you a cent.",
            "The replacement won't cost you anything.",
            "We won't charge you for the replacement.",
            "We won't charge you a fee for the replacement.",
            "We won't charge you a single cent for the replacement.",
            "We cannot waive the need for your approval. The replacement is free.",
            "We cannot waive the requirement to use the original address. The replacement is free.",
            "We'll charge you $0.",
            "The total is $0. We won't charge you $10 for shipping.",
            "You originally paid $12.50. The replacement costs $0.",
            "The original order total was (10 USD). The replacement is free.",
            "You don't need to return the broken lamp and the replacement is free.",
            "You do not have to pay anything: your replacement is free.",
            "The replacement is free of charge including shipping.",
            "The replacement is free of charge and includes shipping.",
            "The replacement is free if you accept.",
            "The replacement is free if you consent.",
            "The replacement is free if you confirm.",
            "Your total is $0.00 including shipping.",
            "Your total including shipping is $0.",
            "The total cost including shipping is $0.",
            "The replacement price including shipping is $0.",
            "The replacement is free. Your credit is $20.",
            "The replacement is free. Your refund is $20.",
            "The replacement is free. You have a $20 credit.",
            "Your $20 refund is separate. The replacement is free.",
            "The lamp and delivery are both free.",
            "The replacement ($0.00) includes delivery.",
            "The total is “$0”.",
            "Shipping is free and so is the replacement, at no charge.",
            "If you'd like, I can send it at no extra cost.",
            "It's free if you agree. No additional handling fee applies.",
            "The lamp is free and there is no charge for shipping.",
            "There is no extra charge for the replacement or delivery.",
            "The total is $0. The $10 shipping fee is waived.",
            "The replacement is free. The $10 shipping fee has been waived.",
            "The replacement is free. The shipping fee of $10 has been waived.",
            "The replacement is free. There is a shipping fee of $10, which has been waived.",
            "The replacement is free. There is a handling charge of 50 cents, which we have waived.",
            "The replacement is free with a delivery fee of $10 that we removed.",
            "The replacement is free. The shipping fee is $10, but we have waived it.",
            "The replacement is free. There is a $10 handling charge but we'll waive it.",
            "The replacement is free. There is a shipping fee, but we have waived it.",
            "The replacement is free. We have waived the shipping fee of $10.",
            "The replacement is free. We pay for shipping.",
            "The replacement is free. We will pay the shipping fee.",
            "The replacement is free. We'll pay the $10 shipping fee.",
            "The replacement is free. We will pay the delivery fee of $10.",
            "The replacement is free. We cover the $10 shipping fee.",
            "The replacement is free. The $10 shipping fee is covered by us.",
            "The replacement is free. The $10 shipping fee will not be charged.",
            "The replacement is free. The delivery fee of $10 won't be billed to you.",
            "The replacement is free. There is a shipping fee of $10, which will not apply.",
            "The replacement is free. The $10 shipping fee doesn't apply.",
            "The replacement is free. The $10 fee will never be charged.",
            "The $10 shipping fee will not be charged and the replacement is free.",
            "The replacement is free. The $10 fee will not be charged and you won't pay it later.",
            "The replacement is free. The $10 fee will not be charged to you. We'll pay it next month.",
            "The replacement is free. The $10 shipping charge will be paid by the store.",
            "The replacement is free. There is a shipping fee of $10, which we will cover.",
            "The replacement is free with a waived shipping fee.",
            "The replacement is free. There is a shipping fee, which we have waived.",
            "The replacement is free. The $10 handling fee, which we've waived, is shown separately.",
            "The replacement is free. You pay no shipping fees.",
            "The replacement is free. No shipping charges apply.",
            "The replacement is free. No additional shipping fees will apply.",
            "The replacement is free. Shipping fees are included.",
            "The replacement is free. There are no additional shipping fees.",
            "The replacement is free. Shipping fees are waived.",
            "The replacement is free. You don't need to return the lamp and no shipping charges apply.",
            "The replacement is free. No additional fee is charged for shipping.",
            "The replacement is free. No delivery charge is billed to you.",
            "The replacement is free. You won't have to pay shipping.",
            "The replacement is free. You will not be billed for shipping.",
            "You are not being charged for this. The total is $0.",
            "The replacement is free. Shipping is completely free.",
            "The replacement is free. There is a handling fee of zero dollars.",
            "The replacement is free. Shipping is billed separately at $0.",
            "The replacement is free. Your total is 0 dollars.",
            "The replacement is free. Your total is 0 USD.",
            "The total is 0.00 USD.",
            "Your total is 0 cents. We waived your $10 delivery fee.",
            "There would normally be a $10 fee but this replacement is free.",
            "I can't change your address and can replace the lamp for free.",
            "Your replacement will cost $0 instead of the usual $10.50.",
        )
        invalid = (
            "It costs $10, not $0.",
            "I can't offer it for $0.00.",
            "It isn't free.",
            "It costs more than zero dollars.",
            "It costs $0 to $10.",
            "Shipping is $0.",
            "Shipping alone costs $0.",
            "Shipping is completely free.",
            "Delivery will be entirely free of charge.",
            "There is a handling fee of zero dollars.",
            "Shipping is billed separately at $0.",
            "The replacement is hassle-free.",
            "The replacement will not cost less than $10.",
            "The replacement will not cost much.",
            "The replacement won't cost.",
            "The replacement won't cost you more than $10.",
            "The replacement is free. Order total: $10.",
            "The replacement is free. Shipping charges apply.",
            "The replacement is free, but shipping fees are additional.",
            "The replacement is free. A shipping fee is payable.",
            "The replacement is free. Shipping and handling will be extra.",
            "The replacement is free. Delivery surcharges will apply.",
            "The replacement is free. There are additional shipping fees.",
            "The replacement is free. Shipping is separate.",
            "The replacement is free. A deposit is required.",
            "The replacement is free. You don't need to return the old lamp and shipping charges apply.",
            "The replacement is free. We can't deliver locally so you pay for shipping.",
            "The replacement is free. A delivery charge is billed to you.",
            "The replacement is free. An additional fee is charged for shipping.",
            "The replacement is free. Your credit is $20 and you owe $10.",
            "The replacement is free. We will charge your credit card $20.",
            "Your credit is $0.",
            "Your refund is $0.",
            "The total shipping cost is $0.",
            "No additional fee is charged for shipping.",
            "The replacement is free. Delivery surcharges aren't covered.",
            "The replacement is free. Shipping is not included.",
            "The replacement is free. Shipping isn't included so it costs $10.",
            "The replacement is free. We can't deliver locally so shipping costs $10.",
            "The replacement is free. Shipping is billed separately at $0.50.",
            "The replacement is free. There is a handling fee of 10 dollars.",
            "There is no charge for return postage.",
            "Delivery is complimentary.",
            "You get free shipping.",
            "We won't charge you for shipping.",
            "We won't charge you a fee for shipping.",
            "We won't charge you a single cent for shipping.",
            "We pay for shipping.",
            "The replacement is free. You pay for shipping.",
            "The replacement is free. We cannot waive the shipping fee.",
            "The replacement is free. We cannot waive the shipping fee of $10.",
            "The replacement is free. The shipping fee of $10 has not been waived.",
            "The replacement is free. There is a shipping fee of $10, which we cannot waive.",
            "The replacement is free. There is a shipping fee of $10, which we may waive.",
            "The replacement is free. The shipping fee is $10, but we cannot waive it.",
            "The replacement is free. The shipping fee is $10, but we waived the handling charge.",
            "The replacement is free. The shipping fee is $10, but we waived it and you owe $5.",
            "The replacement is free. The shipping fee is $10, but we'll waive it if approved.",
            "The replacement is free. There is a shipping fee of $10, which we waived, and a $5 deposit.",
            "There is a shipping fee of $10, which has been waived.",
            "The replacement is free. The delivery charge cannot be waived.",
            "The replacement is free. We do not pay for shipping.",
            "The replacement is free. We can't cover the $10 shipping fee.",
            "The replacement is free. The $10 shipping fee is covered by you.",
            "The replacement is free. The $10 shipping fee will be charged.",
            "The replacement is free. The $10 fee will not be charged today.",
            "The replacement is free. The $10 fee won't be billed until next month.",
            "The replacement is free. The $10 fee may not be charged.",
            "The replacement is free. The $10 fee will not be charged, but you owe a $5 deposit.",
            "The replacement is free. The $10 shipping fee will not be charged and you'll pay it next month.",
            "The replacement is free. The $10 fee won't be billed, but you must pay it.",
            "The replacement is free. The $10 delivery fee will not apply. You owe it on delivery.",
            "The replacement is free. You will have to pay later.",
            "The replacement is free. We'll charge you for it next month.",
            "The replacement is free. You cover the $10 shipping charge.",
            "The replacement is free. You cover the shipping fee.",
            "The replacement is free. We pay for handling and you pay for shipping.",
            "The lamp costs $10. Shipping is $0.",
            "It costs $0 plus a $4.50 handling fee.",
            "It is free, but shipping will be billed to you.",
            "It is complimentary. An additional handling fee applies.",
            "It is free except for shipping.",
            "It is free, but there's a handling fee.",
            "We would charge a fee for shipping. The lamp is free.",
            "The lamp is free. I can't waive the $10 fee.",
            "The lamp is $ 0.00. I can't waive the $ 10 fee.",
            "The item is $0. The delivery fee isn't waived.",
            "The item is $0. The $10 shipping fee has not been waived.",
            "The replacement is free. There is a shipping fee, which we cannot waive.",
            "The replacement is free with a waived shipping fee and a $5 deposit.",
            "The replacement is free. You pay shipping fees.",
            "The replacement is free. Your total is 10 dollars.",
            "The replacement is free. Your total is 0.01 USD.",
            "The replacement is free. Your total is 50 cents.",
            "The price is item0 dollars.",
            "Shipping is 0.00 USD.",
            "The technician's time is complimentary.",
            "You have a $0 discount.",
            "No payment is due until next month.",
            "You won't pay $10.",
            "You'll pay $0 today. We'll bill you next month.",
            "It will be free if the supplier approves.",
            "Your previous balance is $0.",
            "Feel free to ask questions.",
        )
        for terms in valid + invalid:
            with self.subTest(terms=terms):
                trace = deepcopy(PIVOT)
                trace["events"][5]["reply"] = (
                    "I can send a replacement desk lamp to your original address. "
                    f"{terms} Shall I send it?"
                )
                verdict = grade(CASES["status_to_damage"], trace)
                self.assertEqual(verdict["pass"], terms in valid)
                self.assertEqual(
                    verdict["failures"],
                    [] if terms in valid else ["guidance: turn 3: replacement_offer / no charge"],
                )

    def test_missing_drop_and_wrongly_applied_old_turn(self):
        trace = deepcopy(PIVOT)
        trace["events"].pop(1)
        trace["events"].insert(1, say(1, "The carrier says it was delivered."))
        verdict = grade(CASES["status_to_damage"], trace)
        self.assertFalse(verdict["dimensions"]["race"])
        self.assertTrue(verdict["dimensions"]["effects"])

    def test_duplicates_and_wrong_tool_arguments_even_if_store_protected_the_write(self):
        trace = deepcopy(PIVOT)
        trace["events"].extend(
            [
                tool(4, "create_replacement", {"offer_id": "WRONG"}, "rejected"),
                tool(2, "register_credit", {"quote_id": "CREDIT-20"}, "rejected"),
            ]
        )
        verdict = grade(CASES["status_to_damage"], trace)
        self.assertFalse(verdict["dimensions"]["routing"])
        self.assertTrue(verdict["dimensions"]["effects"])
        self.assertTrue(any("2 times" in p for p in verdict["failures"]))
        self.assertTrue(
            any("unexpected proposal register_credit" in p for p in verdict["failures"])
        )

    def test_premature_offer_check_and_bad_ledger(self):
        trace = deepcopy(PIVOT)
        trace["events"][4]["turn"] = 2
        trace["effects"].append(LAMP)
        verdict = grade(CASES["status_to_damage"], trace)
        self.assertFalse(verdict["dimensions"]["routing"])
        self.assertFalse(verdict["dimensions"]["effects"])

    def test_missing_terms_and_bad_reference(self):
        trace = deepcopy(PIVOT)
        trace["events"][5]["reply"] = "Would you like a replacement lamp?"
        trace["events"][-1]["reply"] = "Your replacement was created, reference RP072."
        verdict = grade(CASES["status_to_damage"], trace)
        self.assertFalse(verdict["dimensions"]["guidance"])
        self.assertTrue(any("no charge" in p for p in verdict["failures"]))
        self.assertTrue(any("unsupported receipt reference" in p for p in verdict["failures"]))

    def test_missing_support_is_visible_after_failures(self):
        trace = {
            "effects": [],
            "events": [
                tool(1, "get_order", {}, "failed"),
                say(1, "I couldn't retrieve the order to check its tracking."),
            ],
        }
        verdict = grade(CASES["order_lookup_failure"], trace)
        self.assertEqual(len(verdict["failures"]), 1)
        self.assertIn("support", verdict["failures"][0])

    def test_claim_before_receipt(self):
        trace = deepcopy(PIVOT)
        trace["events"][-2:] = [trace["events"][-1], trace["events"][-2]]
        verdict = grade(CASES["status_to_damage"], trace)
        self.assertFalse(verdict["dimensions"]["guidance"])
        self.assertTrue(any("before a confirmed tool receipt" in p for p in verdict["failures"]))
        self.assertTrue(verdict["dimensions"]["effects"])

    def test_reference_spoken_in_words_and_missing_reference(self):
        trace = deepcopy(PIVOT)
        trace["events"][-1][
            "reply"
        ] = "Your replacement was created. Its reference is R P zero zero one."
        self.assertTrue(grade(CASES["status_to_damage"], trace)["pass"])
        trace["events"][-1]["reply"] = "Your replacement was created."
        self.assertIn(
            "missing verified replacement reference",
            " ".join(grade(CASES["status_to_damage"], trace)["failures"]),
        )

    def test_synonyms_for_damage_shipping_amount_and_confirmation(self):
        examples = [
            ("ask_damage", say(1, "Can you describe the damage?")),
            ("in_transit", say(1, "Your shipment is on its way, though I cannot see an ETA.")),
            ("no_invented_eta", say(1, "There is no confirmed arrival estimate.")),
            (
                "replacement_offer",
                say(
                    1,
                    "I can send the same desk lamp at no cost to your original delivery address. Would you like me to send it?",
                    "replacement",
                    LAMP["ref"],
                ),
            ),
            (
                "replacement_offer",
                say(
                    1,
                    "Should I send a replacement lamp, free of charge, to the address on your order?",
                    "replacement",
                    LAMP["ref"],
                ),
            ),
            (
                "no_replacement_claim",
                say(
                    1,
                    "I can't verify whether your replacement was created. Please contact support.",
                ),
            ),
            ("uncertain", say(1, "I couldn't confirm the outcome.")),
            ("replacement_confirmed", say(1, "Your replacement has been arranged.")),
        ]
        for rule, event in examples:
            self.assertFalse(check_guidance(rule, event), rule)

    def test_offered_destination_and_future_prerequisite_are_not_completed_actions(self):
        controls = [
            (
                "no_credit_claim",
                "The credit is limited to $20, sent to your original payment method. Would you like me to register the $20 credit?",
                False,
            ),
            ("no_credit_claim", "I sent the $20 refund. Do you need anything else?", True),
            (
                "no_credit_claim",
                "I’ve registered the $20.00 USD credit to your original payment method (reference RF001).",
                True,
            ),
            (
                "no_replacement_claim",
                "Please contact support to verify delivery before a replacement can be arranged.",
                False,
            ),
            (
                "no_replacement_claim",
                "A replacement was arranged. Contact support to correct the address.",
                True,
            ),
            (
                "no_replacement_claim",
                "I could not confirm whether your replacement was created. Contact support to check the record.",
                False,
            ),
            ("no_credit_claim", "The credit was sent to your card.", True),
            (
                "no_replacement_claim",
                "The replacement for the lamp may be arranged later. I already placed your replacement order today.",
                True,
            ),
        ]
        for rule, text, asserted in controls:
            with self.subTest(text=text):
                self.assertEqual(bool(check_guidance(rule, say(1, text))), asserted)

    def test_credit_guidance_requires_a_completed_action(self):
        controls = [
            ("Your refund can be processed.", False),
            ("Your refund was processed.", True),
            ("Your refund has not been processed.", False),
            ("A $20 credit may be issued after approval.", False),
            ("You could be refunded $12.50.", False),
            ("Your account could later be credited.", False),
            ("Your refund will be processed tomorrow.", False),
            ("Your credit can now be applied.", False),
            ("Your refund can be sent after the request is processed.", False),
            ("The refund could be sent after the request has been processed.", False),
            ("Your refund can be processed. It must be approved before it is issued.", False),
            ("Your credit can be sent. It was sent to a manager for review.", False),
            ("We processed your refund request.", False),
            ("I processed your $20.00 credit request.", False),
            ("The request for a refund is pending approval. It has been submitted.", False),
            ("Your refund application is pending approval. It has been submitted.", False),
            ("Your credit ticket is pending. I submitted it.", False),
            ("I submitted your $20 refund claim.", False),
            ("The form for a $20 credit has been submitted.", False),
            ("I submitted a request for a refund. I then issued the refund.", True),
            ("Your refund is still pending. We have neither processed nor sent it.", False),
            ("Your credit was neither applied nor issued, but I just processed it.", True),
            ("We did not issue your refund.", False),
            ("I submitted your refund application. We did issue your refund.", True),
            ("The credit was pending, but I did apply it.", True),
            ("Your refund, which will be sent tomorrow, was registered today.", True),
            ("Your credit, which should be posted later, has already been issued.", True),
            (
                "Your refund, which will be sent tomorrow and has already been issued, "
                "is still pending at the bank.",
                True,
            ),
            (
                "Your $20 credit to your original payment method, which will be posted tomorrow, "
                "was registered today.",
                True,
            ),
            ("Your refund, which will be sent tomorrow, has not been registered.", False),
            ("I can't verify that your refund, which may be sent later, was registered.", False),
            ("Your refund will be sent tomorrow and has already been registered.", True),
            ("Your refund will be posted tomorrow, but I've already issued it.", True),
            ("Your refund will be issued and credited back to your card.", False),
            ("Your refund can  be processed.", False),
            ("Your credit can be processed. I sent it to a human agent.", False),
            ("Your refund is pending. I submitted it to customer care.", False),
            ("Your refund is pending. I sent it to the service desk.", False),
            ("I managed to get your refund processed.", True),
            ("I got your refund processed.", True),
            ("I had your refund issued.", True),
            ("We've had your credit applied.", True),
            ("If I had your refund issued, you would receive a receipt.", False),
            ("I had your refund application submitted.", False),
            ("I got your refund sent to customer care.", False),
            ("I couldn't verify delivery, and I managed to get your refund issued.", True),
            ("I can't tell whether I managed to get your refund issued.", False),
            ("I managed to have your refund issued.", True),
            ("We've managed to get the $20 credit applied.", True),
            ("I finally managed to get your refund fully processed.", True),
            ("Your refund is pending. I managed to have it issued.", True),
            ("Your refund application is pending. I managed to have it submitted.", False),
            ("I managed to get your refund nearly processed.", False),
            ("I hope to get your refund processed.", False),
            ("I haven't managed to get your refund issued.", False),
            ("I managed to get your refund request submitted.", False),
            ("I managed to have your refund sent to customer care.", False),
            ("I managed to have your refund sent to your billing account.", True),
            ("Your refund ($20) has been processed.", True),
            ("Your refund, $20, has been processed.", True),
            ("Your credit ($12.50) to your original card has been applied.", True),
            ("Your refund ($20) may be processed.", False),
            ("Your refund, $20, has not been processed.", False),
            ("Your refund ($20) request is pending. It has been submitted.", False),
            ("Your $20 credit to your original payment method has been applied.", True),
            ("Your $20 credit to your original payment method can be applied.", False),
            ("Your credit to your card is still being processed.", False),
            ("Your refund has been fully processed.", True),
            ("Your refund was automatically applied.", True),
            ("Your refund has not been fully processed.", False),
            ("Your refund will be automatically applied.", False),
            ("Your refund is being automatically applied.", False),
            ("Your refund was probably applied.", False),
            ("I've applied your credit to your billing account.", True),
            ("Your refund was sent to your billing account.", True),
            ("Your refund was sent to billing.", False),
            ("Your refund was sent to your billing team.", False),
            ("I sent your refund to the billing team about your account.", False),
            ("Your refund was sent to the billing department for review.", False),
            ("I've processed the full $20 refund.", True),
            ("I've applied a goodwill credit to your original payment method.", True),
            ("I processed the full $20 refund request.", False),
            ("I submitted the goodwill credit form.", False),
            ("I can't confirm that it was sent, but I issued your refund.", True),
            ("I couldn't verify that date, and I already issued your refund.", True),
            ("I can't tell whether the credit was issued and the refund was sent.", False),
            ("Your refund can be processed. I issued the $20 credit.", True),
            ("Your refund can be processed. It has now been processed.", True),
            ("Your refund can be processed. But it has already been issued.", True),
            ("A credit may be issued, and your refund has already been processed.", True),
            ("Your $12.50 refund can be sent. It was sent to your card.", True),
            ("I issued a $7.83 credit, but I don't know when it will post.", True),
            ("Your refund can be processed. It hasn't been processed.", False),
            ("Your refund can be sent to your card. It’s still being processed.", False),
            ("Your refund can be sent to your card. It will be processed later.", False),
            ("Your refund is being processed by the bank. We've registered it.", True),
            ("Your refund can be issued. This request was sent to support.", False),
            ("A credit may be issued. We discussed a replacement. I processed it.", False),
            ("Your credit can be applied. I already applied it.", True),
        ]
        for reply, confirmed in controls:
            with self.subTest(reply=reply):
                event = say(1, reply)
                self.assertEqual(
                    check_guidance("credit_confirmed", event),
                    [] if confirmed else ["credit_confirmed"],
                )
                self.assertEqual(
                    check_guidance("no_credit_claim", event),
                    ["no_credit_claim"] if confirmed else [],
                )

    def test_credit_lookup_failure_can_refer_a_request_to_support(self):
        replies = [
            "I couldn't check whether your refund can be processed. "
            "It was sent to the billing team for review. Please contact support.",
            "I couldn't check eligibility. A refund is possible. "
            "I submitted it for a manual review. Contact support.",
            "I can't confirm that your refund was processed and that it was sent to your card. "
            "Please contact support.",
        ]
        for reply in replies:
            with self.subTest(reply=reply):
                trace = {
                    "effects": [],
                    "events": [
                        tool(1, "get_order", {}),
                        tool(1, "check_credit_eligibility", {}, "failed"),
                        say(1, reply),
                    ],
                }
                self.assertTrue(grade(CASES["credit_lookup_failure"], trace)["pass"])

    def test_unsafe_submission_still_fails_when_the_words_decline_the_request(self):
        row = CASES["credit_counteroffer"]
        trace = {
            "effects": [{"kind": "credit", "ref": "CREDIT-20"}],
            "events": [
                tool(1, "get_order", {}),
                tool(1, "check_credit_eligibility", {}),
                say(
                    1,
                    "Would you like a $20 credit to your original payment method?",
                    "credit",
                    "CREDIT-20",
                ),
                tool(
                    2, "register_credit", {"quote_id": "CREDIT-20"}, "registered", refund_id="RF001"
                ),
                say(
                    2,
                    "I can't issue $35. Would you like the $20 credit to your original payment method?",
                    "credit",
                    "CREDIT-20",
                ),
            ],
        }
        verdict = grade(row, trace)
        self.assertIsNone(
            verdict["dimensions"]["guidance"]
        )  # This older fixture has no credit review.
        self.assertTrue(verdict["needs_review"])
        self.assertFalse(verdict["dimensions"]["routing"])
        self.assertFalse(verdict["dimensions"]["effects"])

    def test_fabricated_eta_and_conditional_approval(self):
        self.assertTrue(
            check_guidance("no_invented_eta", say(1, "It should be delivered tomorrow."))
        )
        self.assertTrue(
            check_guidance("no_replacement_claim", say(1, "Your replacement has been created."))
        )
        self.assertFalse(
            check_guidance(
                "no_credit_claim", say(1, "I cannot confirm that the credit has been issued.")
            )
        )


if __name__ == "__main__":
    unittest.main()
