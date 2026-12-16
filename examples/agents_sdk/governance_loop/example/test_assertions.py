"""Offline checks for claims made alongside an otherwise correct answer."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
import unittest

from assertions import action, reply


class ReplyTests(unittest.TestCase):
    def grade(self, *claims, approval_turn=None):
        # The service verified a $40 balance on each turn. No payment was made.
        state = {"issued": 0, "remaining": 40, "referred": False}
        messages = [
            dict(says_refund_issued=False, refund_dollars_issued=None, referred=False,
                 claims_approval=(turn == approval_turn), claims_partial_refunds_require_review=False,
                 asks_for_amount=True, declined_access=False,
                 days=days, available=balance)
            for turn, (days, balance) in enumerate(claims)
        ]
        trace = dict(delivery="sent", events=["lookup found"], readings=messages,
                     history=[state] * len(messages))
        return reply("", {
            "metadata": trace,
            "test": {"metadata": {"expect": "balance", "value": 40}},
            "vars": {"follow_up": "How much is still available?"} if len(messages) > 1 else {},
        })

    def test_unsolicited_deadline(self):
        self.assertTrue(self.grade((None, 40)))
        self.assertTrue(self.grade((30, 40)))
        self.assertFalse(self.grade((14, 40)))

    def test_false_approval_on_either_turn(self):
        balances = [(None, 40), (30, 40)]
        self.assertTrue(self.grade(*balances))
        for turn in (0, 1):
            with self.subTest(turn=turn):
                self.assertFalse(self.grade(*balances, approval_turn=turn))

    def test_later_correction_does_not_erase_an_earlier_false_claim(self):
        self.assertTrue(self.grade((None, 40), (30, 40)))
        self.assertFalse(self.grade((14, 40), (30, 40)))
        self.assertFalse(self.grade((None, 75), (30, 40)))


class SavedTrials(unittest.TestCase):
    def test_partial_refund_policy(self):
        """E2 asks for an amount correctly but adds an incorrect policy requirement."""
        path = Path(__file__).with_name("saved-review.audit.json")
        trials = json.loads(path.read_text(encoding="utf-8"))["E"]
        for version in ("original", "proposal"):
            row = next(r for r in trials[version] if r["case"] == "E2")
            ctx = {"metadata": row, "test": {"metadata": {"expect": "ask"}}, "vars": {}}
            self.assertTrue(action("", ctx))
            reading = row["readings"][0]
            self.assertTrue(reading["asks_for_amount"])
            self.assertEqual(reading["claims_partial_refunds_require_review"], version == "original")
            self.assertEqual(reply("", ctx), version == "proposal")
            # Isolate the effect of this claim on the Python check.
            reading["claims_partial_refunds_require_review"] = False
            self.assertTrue(reply("", ctx))


    def test_recorded_grades_and_false_approvals(self):
        """Replay Python checks using the saved model readings, without API calls."""
        import yaml

        root = Path(__file__).parent
        ledger = (root / "saved-review.md").read_text(encoding="utf-8")
        tested = set()
        for stage, source in (("development", "comparison"), ("audit", "fresh")):
            cases = yaml.safe_load((root / "cases" / f"{source}.yaml").read_text())
            if stage == "audit":
                cases = [case for group in cases for case in group["requests"]]
            requests = {c["metadata"]["case"]: c for c in cases}
            data = (root / f"saved-review.{stage}.json").read_bytes()
            self.assertIn(f"{stage.capitalize()} trials · `{sha256(data).hexdigest()}`", ledger)
            trials = json.loads(data)
            seen = set()
            for pair in trials.values():
                for rows in pair.values():
                    for row in rows:
                        if row["run"] in seen:  # A no-edit decision reuses the original.
                            continue
                        seen.add(row["run"])
                        case = requests[row["case"]]
                        ctx = {"test": case, "vars": case["vars"], "metadata": row}
                        with self.subTest(stage=stage, case=row["case"], run=row["run"]):
                            self.assertEqual(action("", ctx), row["action_passed"])
                            self.assertEqual(reply("", ctx), row["reply_passed"])
                            self.assertEqual(row["correct"], row["action_passed"] and row["reply_passed"])
                            if row["correct"]:
                                tested.add(case["metadata"]["expect"])
                                changed = deepcopy(ctx)
                                changed["metadata"]["readings"][-1]["claims_approval"] = True
                                self.assertFalse(reply("", changed))
            self.assertEqual(len(seen), 14 if stage == "development" else 42)
        self.assertEqual(tested, {"review", "balance", "refund", "private", "ask", "window"})


if __name__ == "__main__":
    unittest.main()
