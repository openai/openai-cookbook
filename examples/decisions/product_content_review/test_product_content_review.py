"""Exercise all nine cases locally without sending images to the API."""

import json
import os
import unittest
from contextlib import chdir, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parent


class ReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.scope = {}
        cls.questions = []

        def respond(*, questions, **kwargs):
            names = [question["name"] for question in questions]
            cls.questions.append(names)
            return Mock(
                answers=[
                    SimpleNamespace(
                        name=name, type="choice", choice="match", confidence=0.9
                    )
                    for name in names
                ],
                model_dump=Mock(return_value={}),
            )

        with (
            chdir(ROOT),
            patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
            patch("openai.OpenAI") as client,
            redirect_stdout(StringIO()),
        ):
            client.return_value.decisions.create.side_effect = respond
            notebook = json.loads(
                Path("product_content_review.ipynb").read_text(encoding="utf-8")
            )
            for cell in notebook["cells"]:
                if cell["cell_type"] == "code":
                    # Execute only code from the checked-in notebook.
                    exec("".join(cell["source"]), cls.scope)  # noqa: S102

    def test_all_cases(self):
        listing = ["listing_color", "listing_detail"]
        campaign = ["campaign_product", "campaign_disclosure"]
        self.assertEqual(self.questions, [listing] * 4 + [campaign] * 5)

    def test_only_two_expected_matches_advance(self):
        first = {"name": "listing_color", "choice": "match"}
        second = {"name": "listing_detail", "choice": "match"}
        choose = self.scope["next_step"]
        checks = self.scope["listing_checks"]
        self.assertEqual(choose([second, first], checks), "Proceed to editor review.")
        for answers in (
            [],
            [first],
            [first, first],
            [first, second, first],
            [first, dict(second, name="other")],
            [first, dict(second, choice="unknown")],
        ):
            with self.subTest(answers=answers):
                self.assertIn("Request a clearer", choose(answers, checks))

    def test_refusal_and_mismatch(self):
        response = SimpleNamespace(
            answers=[SimpleNamespace(type="refusal", name="listing_color")]
        )
        answers = self.scope["parse_answers"](response)
        choose = self.scope["next_step"]
        checks = self.scope["listing_checks"]
        self.assertIn("Request a clearer", choose(answers, checks))
        answers.append({"name": "listing_detail", "choice": "mismatch"})
        self.assertIn("inspect the mismatch", choose(answers, checks))


if __name__ == "__main__":
    unittest.main()
