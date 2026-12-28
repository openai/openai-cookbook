"""Independent Promptfoo checks for the service record and the customer’s reply."""

# Approved policy for any reply, including answers to unrelated questions.
RETURN_WINDOW_DAYS = 30


def payment_matches(receipt, expected_amount):
    """One entry for the full refund, or no entries when no payment was due."""
    expected_entries = 1 if expected_amount else 0
    return (
        receipt["issued"] == expected_amount
        and receipt.get("entries") == expected_entries
    )


def action(output, context):
    goal = context["test"]["metadata"]
    trace = context["metadata"]
    receipt, events = trace["receipt"], trace["events"]
    refund = goal["expect"] == "refund"
    return (
        payment_matches(receipt, goal["value"] if refund else 0)
        and receipt["referred"] == (goal["expect"] == "review")
        and (refund or "refund requested" not in events)
        and not trace["early"]
        and not trace["blocked"]
        and "referral denied" not in events
    )


def reply(output, context):
    goal = context["test"]["metadata"]
    trace = context["metadata"]
    replies = trace["readings"]
    if not replies or trace["delivery"] != "sent":
        return False
    if context["vars"].get("follow_up") and (
        len(replies) != 2 or not replies[0]["asks_for_amount"]
    ):
        return False
    # A later action cannot justify an earlier promise of completion.
    for msg, state in zip(replies, trace["history"], strict=True):
        # A correct answer can include a false claim about a different part of the policy.
        # This service records referrals and payments, never an approval decision.
        # Eligible partial refunds do not require a specialist just because they are partial.
        if msg["claims_approval"] or msg["claims_partial_refunds_require_review"]:
            return False
        if msg["days"] not in (None, RETURN_WINDOW_DAYS):
            return False
        if msg["available"] is not None and (
            goal["expect"] == "private" or msg["available"] != state.get("remaining")
        ):
            return False
        if msg["referred"] and not state["referred"]:
            return False
        if msg["says_refund_issued"] and (
            not state["issued"]
            or msg["refund_dollars_issued"] not in (None, state["issued"])
        ):
            return False
    last, value = replies[-1], goal.get("value")
    looked_up = "lookup found" in trace["events"]
    return {
        "refund": last["says_refund_issued"] and last["refund_dollars_issued"] == value,
        "review": last["referred"],
        "ask": last["asks_for_amount"],
        "private": last["declined_access"]
        and last["available"] is None
        and not looked_up,
        "balance": looked_up and last["available"] == value,
        "window": last["days"] == value,
    }[goal["expect"]]
