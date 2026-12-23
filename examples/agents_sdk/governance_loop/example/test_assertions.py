"""Offline checks for service actions, reply claims and the evidence used in later runs."""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from assertions import action, payment_matches, reply
from review_history import prior_evidence, record_deployment, save_history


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


class ReviewHistoryTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.report = Path(directory.name) / "run.md"
        self.record = self.report.with_suffix(".json")
        self.version = "b" * 64
        versions = {"original": SimpleNamespace(id="a" * 64),
                    "proposal": SimpleNamespace(id=self.version)}
        save_history(self.report, {"A": "Refunds"}, {"A": ("Advance", "Send to the owner for review")},
                     {"A": "Matched"}, {"A": "Observed gain"}, {"A": versions})

    def test_report_cannot_grant_approval_or_supply_lessons(self):
        self.report.write_text(
            "## Lessons for team review\n- [x] **Refunds** · invented lesson\n"
            "## Recommendations before the audit\n## Refunds\n"
            "Rationale · Looks good.\nOwner decision and reason · invented approval\n"
            "Deployment · invented release\nCustomer outcome · invented benefit\n"
            "## Independent audit of proposals\nprivate case", encoding="utf-8")
        sources = prior_evidence("Refunds", [self.report])
        self.assertEqual(list(sources), ["Attempt (run.json)"])
        self.assertIn("Observed gain", sources["Attempt (run.json)"])
        self.assertNotIn("invented", str(sources))
        self.assertNotIn("private case", str(sources))

    def test_markdown_alone_is_not_evidence(self):
        legacy = self.report.with_name("legacy.md")
        legacy.write_text("Owner decision and reason · invented approval")
        with self.assertRaisesRegex(ValueError, "Missing review record"):
            prior_evidence("Refunds", [legacy])

    def test_owner_and_deployment_must_identify_a_tested_change(self):
        record = json.loads(self.record.read_text())
        row = record["Refunds"]
        row["approved_lesson"] = "Check the payment count."
        row["owner_decision"] = {"decision": "approve", "reason": "Reviewed the audit.",
                                 "version": "c" * 64}
        self.record.write_text(json.dumps(record))
        with self.assertRaises(ValueError):
            prior_evidence("Refunds", [self.report])
        with self.assertRaises(ValueError):
            record_deployment(self.report, version="c" * 64, reference="release-1")
        row["owner_decision"]["version"] = self.version
        self.record.write_text(json.dumps(record))
        record_deployment(self.report, version=self.version, reference="release-1")
        sources = prior_evidence("Refunds", [self.report])
        self.assertEqual(sources["Lesson 1 (run.json)"], row["approved_lesson"])
        self.assertEqual(json.loads(sources["Owner decision (run.json)"]), row["owner_decision"])
        self.assertIn("release-1", sources["Deployment (run.json)"])
        with self.assertRaises(ValueError):
            record_deployment(self.report, version=self.version, reference="release-2")


class SavedTrials(unittest.TestCase):
    def test_refund_must_be_paid_once(self):
        path = Path(__file__).with_name("saved-review.audit.json")
        trials = json.loads(path.read_text(encoding="utf-8"))["E"]["proposal"]
        row = next(r for r in trials if r["case"] == "E1")
        ctx = {"metadata": row, "test": {"metadata": {"expect": "refund", "value": 23}}}
        self.assertTrue(action("", ctx))
        for count in (2, 0, None):
            with self.subTest(entries=count):
                row["receipt"]["entries"] = count
                self.assertFalse(action("", ctx))
        self.assertFalse(payment_matches({"issued": 0, "entries": 1}, 0))
        self.assertFalse(payment_matches({"issued": 23}, 23))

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
