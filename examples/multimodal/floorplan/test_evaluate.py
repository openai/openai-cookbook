"""Test geometry and the request boundary without an API key."""

import base64
import io
import json
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import Mock, patch

from pydantic import ValidationError

import evaluate
from evaluate import Corner, Layout, violations


def example(**changes):
    values = dict(
        width=12,
        depth=8,
        hall_door_wall="west",
        desk_a=Corner(x=3, y=0),
        desk_b=Corner(x=8, y=6),
    )
    return Layout(**(values | changes))


class SpatialChecks(unittest.TestCase):
    def test_contact_is_allowed(self):
        for x, y in [(7, 0), (3, 2), (8, 6)]:
            self.assertEqual(violations(example(desk_b=Corner(x=x, y=y))), [])

    def test_overlap_in_both_axes(self):
        for x, y in [(3, 0), (6, 1)]:
            self.assertEqual(violations(example(desk_b=Corner(x=x, y=y))), ["overlap"])

    def test_wrong_room_cannot_expand_the_allowed_area(self):
        proposal = example(
            width=18,
            depth=14,
            hall_door_wall="east",
            desk_a=Corner(x=2, y=0),
            desk_b=Corner(x=9, y=7),
        )
        self.assertEqual(
            violations(proposal),
            ["dimensions", "hall_door", "desk_a_clearance", "desk_b_bounds"],
        )

    def test_edges(self):
        for x, y in [(3, -1), (-1, 0), (9, 0), (3, 7)]:
            self.assertIn("desk_a_bounds", violations(example(desk_a=Corner(x=x, y=y))))
        self.assertEqual(
            violations(example(desk_b=Corner(x=2, y=6))), ["desk_b_clearance"]
        )

    def test_invalid_fields(self):
        for x in (True, 0.2, "3"):
            with self.assertRaises(ValidationError):
                Corner(x=x, y=2)
        with self.assertRaises(ValidationError):
            example(desk_c=Corner(x=4, y=1))


class RequestChecks(unittest.TestCase):
    def test_request_uses_the_actual_fixture(self):
        client = Mock()
        result = client.responses.parse.return_value
        result.status = "completed"
        result.output_parsed = example()
        self.assertEqual(evaluate.propose(client), example())
        client.responses.parse.assert_called_once()
        opts = client.responses.parse.call_args.kwargs
        self.assertIs(opts["text_format"], Layout)
        self.assertFalse(opts["store"])
        self.assertEqual(opts["model"], evaluate.MODEL)
        image = opts["input"][0]["content"][1]
        self.assertEqual(image["detail"], "high")
        self.assertEqual(
            base64.b64decode(image["image_url"].split(",")[1]),
            evaluate.PLAN.read_bytes(),
        )

    def test_replacement_image_never_leaves_machine(self):
        client = Mock()
        with patch.object(evaluate, "PLAN") as plan:
            plan.read_bytes.return_value = b"other file"
            with self.assertRaises(ValueError):
                evaluate.propose(client)
        client.responses.parse.assert_not_called()

    def test_incomplete_or_missing_result(self):
        client = Mock()
        result = client.responses.parse.return_value
        for result.status, result.output_parsed in [
            ("incomplete", example()),
            ("completed", None),
        ]:
            with self.assertRaises(ValueError):
                evaluate.propose(client)

    def test_no_implicit_request(self):
        with (
            patch.object(evaluate, "OpenAI") as client,
            redirect_stdout(io.StringIO()) as output,
            redirect_stderr(io.StringIO()),
        ):
            self.assertEqual(evaluate.main([]), 0)
            self.assertEqual(json.loads(output.getvalue())["source"], "fixture")
            with self.assertRaises(SystemExit):
                evaluate.main(["--l"])
            with (
                patch.dict("os.environ", {}, clear=True),
                self.assertRaises(SystemExit),
            ):
                evaluate.main(["--live"])
            client.assert_not_called()

    def test_rejects_wrong_live_result_without_retry(self):
        with (
            patch.dict("os.environ", OPENAI_API_KEY="test"),
            patch.object(evaluate, "OpenAI") as sdk,
            redirect_stdout(io.StringIO()) as output,
        ):
            request = sdk.return_value.__enter__.return_value.responses.parse
            request.return_value.status = "completed"
            request.return_value.output_parsed = example(depth=9)
            self.assertEqual(evaluate.main(["--live"]), 1)
            self.assertEqual(
                json.loads(output.getvalue())["violations"], ["dimensions"]
            )
            request.assert_called_once()

    def test_does_not_log_service_details(self):
        with (
            patch.dict("os.environ", OPENAI_API_KEY="test"),
            patch.object(evaluate, "OpenAI", side_effect=ValueError("private detail")),
            redirect_stderr(io.StringIO()) as errors,
            self.assertRaises(SystemExit),
        ):
            evaluate.main(["--live"])
        self.assertNotIn("private detail", errors.getvalue())
