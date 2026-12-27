"""Exercise all nine requests and the review policy offline."""

import io
import json
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import review  # noqa: E402


class ReviewTests(unittest.TestCase):
    def setUp(self):
        self.data = review.checked_json(review.ROOT / "cases.json", review.CASES_HASH)
        self.hashes = review.checked_json(
            review.ROOT / "images/provenance.json", review.MANIFEST_HASH
        )["files"]

    def test_known_mismatch(self):
        records = {item["case"]: item for item in review.run()}
        self.assertEqual(len(records), 9)
        self.assertEqual(records["case_02"]["answers"][0]["choice"], "mismatch")
        self.assertEqual(records["case_02"]["action"], "inspect_mismatch")
        self.assertEqual(records["case_04"]["action"], "request_evidence")
        self.assertEqual(records["case_05"]["action"], "editor_review")
        self.assertEqual(records["case_07"]["action"], "inspect_mismatch")
        self.assertEqual(records["case_08"]["action"], "request_evidence")

    def test_requests_use_right_evidence_without_giving_away_labels(self):
        for case in self.data["cases"]:
            with self.subTest(case=case["id"]):
                request = review.request(self.data, case, self.hashes)
                self.assertEqual(request["model"], "gpt-6-luna")
                campaign = case["stage"] == "campaign"
                reference = (
                    "backpack_campaign.png" if campaign else "backpack_reference.png"
                )
                parts = request["input"][0]["content"]
                images = [part for part in parts if part["type"] == "input_image"]
                self.assertEqual(len(images), 1 if campaign else 2)
                self.assertEqual(
                    images[0], review.image_part("images/" + reference, self.hashes)
                )
                candidate = review.image_part(case["candidate_image"], self.hashes)
                if not campaign:
                    self.assertEqual(images[1], candidate)
                self.assertEqual(
                    set(parts[1]["data"]),
                    {
                        "catalog",
                        "campaign_requirements" if campaign else "photo_metadata",
                    },
                )
                self.assertNotIn(case["title"], str(parts[1]))
                questions = request["questions"]
                self.assertEqual(
                    [q["name"] for q in questions],
                    ["campaign_product", "campaign_disclosure"]
                    if campaign
                    else ["listing_color", "listing_detail"],
                )
                for q in questions:
                    self.assertEqual(
                        q["instructions"][1:], [candidate] if campaign else []
                    )
                    self.assertEqual(q["type"], "choice")
                    self.assertNotIn(case["title"], q["instructions"][0]["text"])

    def test_only_one_match_for_each_required_check_advances(self):
        a = {"name": "color", "choice": "match"}
        b = {"name": "pocket", "choice": "match"}
        checks = ["color", "pocket"]
        self.assertEqual(review.next_step([b, a], checks), "editor_review")
        for answers in [
            [],
            [a],
            [a, a],
            [a, b, a],
            [a, dict(b, name="other")],
            [a, dict(b, choice="unknown")],
        ]:
            self.assertEqual(review.next_step(answers, checks), "request_evidence")
        self.assertEqual(review.next_step([], []), "request_evidence")

    def test_refusal_and_mismatch(self):
        client = Mock()
        result = client.decisions.create.return_value
        result.answers = [SimpleNamespace(type="refusal", name="listing_color")]
        case = self.data["cases"][0]
        unresolved = review.review(self.data, case, self.hashes, client)
        self.assertEqual(unresolved["action"], "request_evidence")
        self.assertIsNone(unresolved["answers"][0]["confidence"])
        result.answers.append(
            SimpleNamespace(
                type="choice", name="listing_detail", choice="mismatch", confidence=0.9
            )
        )
        mismatch = review.review(self.data, case, self.hashes, client)
        self.assertEqual(mismatch["action"], "inspect_mismatch")
        self.assertEqual(mismatch["answers"][1]["confidence"], 0.9)

    def test_changed_files_block_request(self):
        client = Mock()
        with patch.object(Path, "read_bytes", return_value=b"different"):
            with self.assertRaises(ValueError):
                review.review(self.data, self.data["cases"][0], self.hashes, client)
            with self.assertRaises(ValueError):
                review.run(client)
        client.decisions.create.assert_not_called()

    def test_path_escape_rejected(self):
        for path in ("images/../cases.json", "../cases.json", "/other.png"):
            with self.assertRaises(ValueError):
                review.image_part(path, self.hashes)

    def test_cli_defaults_to_fixture(self):
        with (
            patch.object(review, "OpenAI") as sdk,
            redirect_stdout(io.StringIO()) as output,
            redirect_stderr(io.StringIO()),
            patch.dict("os.environ", {}, clear=True),
        ):
            review.main([])
            self.assertEqual(json.loads(output.getvalue())["source"], "fixture")
            for args in (["--l"], ["--live"]):
                with self.assertRaises(SystemExit):
                    review.main(args)
            sdk.assert_not_called()

    def test_live_mode_calls_api_for_every_case(self):
        client = Mock()
        client.decisions.create.return_value.answers = []
        results = review.run(client)
        self.assertEqual(client.decisions.create.call_count, 9)
        self.assertTrue(all(item["action"] == "request_evidence" for item in results))

    def test_service_errors_are_redacted(self):
        with (
            patch.dict("os.environ", OPENAI_API_KEY="test"),
            patch.object(review, "OpenAI") as sdk,
            redirect_stderr(io.StringIO()) as errors,
            redirect_stdout(io.StringIO()) as out,
        ):
            create = sdk.return_value.__enter__.return_value.decisions.create
            create.side_effect = ValueError("sensitive detail")
            with self.assertRaises(SystemExit):
                review.main(["--live"])
            self.assertEqual(out.getvalue(), "")
            self.assertNotIn("sensitive", errors.getvalue())
            create.assert_called_once()


if __name__ == "__main__":
    unittest.main()
