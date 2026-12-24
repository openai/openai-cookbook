"""Offline request, extraction, pixel validation and cleanup checks."""

import base64
import hashlib
import io
import os
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import png
from pydantic import ValidationError

import read_documents as docs
from regions import Region, Regions, boxes_in_pixels, crop_year, fixture

FEET = Region(label="square_feet", box=[628, 378, 674, 492])
YEAR = Region(label="year_built", box=[889, 386, 936, 477])
LOCATIONS = Regions(fields=[YEAR, FEET])
PLAN = docs.Plan(
    east_of_kitchen="Dining",
    south_of_study="Bedroom 2",
    bedroom_1_square_feet=168,
    bedroom_2_square_feet=96,
)
CHART = docs.Chart(
    largest_increase="Online Sales",
    largest_decline="Retail Partners",
    increase_in_millions=0.14,
    decline_in_millions=-0.05,
)
ANSWERS = [
    docs.Property(square_feet=1200, year_built=2005),
    docs.Listing(
        section="Ticket To\nThe Arts", first_play="Crumbs from the Table of Joy"
    ),
    PLAN,
    CHART,
    docs.Bracket(
        womens_champion="L.S.U.",
        womens_runner_up="Iowa",
        mens_champion="Connecticut",
        mens_runner_up="S.D. State",
    ),
    LOCATIONS,
    docs.Year(year_built=2005),
]


def response(answer):
    tool = SimpleNamespace(
        type="code_interpreter_call", status="completed", container_id="test-container"
    )
    return SimpleNamespace(
        status="completed",
        output_parsed=answer,
        output=[tool] if answer is LOCATIONS else [],
    )


def pixels(image):
    width, height, rows, _ = png.Reader(bytes=image).asRGBA8()
    return width, height, b"".join(map(bytes, rows))


class DocumentTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.section = fixture("form")

    def setUp(self):
        self.api = MagicMock()
        self.api.files.create.return_value.id = "test-file"
        self.api.containers.create.return_value.id = "test-container"
        self.api.files.delete.return_value = SimpleNamespace(
            id="test-file", deleted=True
        )
        self.api.containers.delete.return_value = None

    def check_cleanup(self):
        self.api.files.delete.assert_called_once_with("test-file")
        self.api.containers.delete.assert_called_once_with("test-container")

    def test_seven_calls_send_only_reviewed_pixels(self):
        self.api.responses.parse.side_effect = list(map(response, ANSWERS))
        result = docs.run(self.api)
        self.assertEqual(result["Year"], {"year_built": 2005})
        requests = [call.kwargs for call in self.api.responses.parse.call_args_list]
        self.assertEqual([x["text_format"] for x in requests], list(map(type, ANSWERS)))
        sent = []
        for request in requests:
            self.assertFalse(request["store"])
            self.assertEqual(request["model"], docs.MODEL)
            image = request["input"][0]["content"][1]
            self.assertEqual(image["detail"], "original")
            prefix, data = image["image_url"].split(",", 1)
            self.assertEqual(prefix, "data:image/png;base64")
            sent.append(base64.b64decode(data, validate=True))
        self.assertEqual(
            sent[:6],
            [
                self.section,
                fixture("page"),
                fixture("plan"),
                fixture("chart"),
                fixture("bracket"),
                self.section,
            ],
        )
        width, height, raw = pixels(self.section)
        self.assertEqual((width, height), (1570, 265))
        self.assertEqual(
            hashlib.sha256(raw).hexdigest(),
            "30e03c84ff7840850e3a07d761a368223b5b82aad8c374c13ff79e68a6f9a858",
        )
        # A separate pixel oracle catches off-by-one errors in both axes.
        expected = b"".join(
            raw[4 * (y * width + 1388) : 4 * (y * width + 1479)] for y in range(94, 135)
        )
        self.assertEqual(pixels(sent[-1]), (91, 41, expected))
        self.assertEqual(requests[1]["text"], {"verbosity": "high"})
        self.assertEqual(
            requests[5]["tools"],
            [{"type": "code_interpreter", "container": "test-container"}],
        )
        upload = self.api.files.create.call_args.kwargs
        self.assertEqual(upload["file"][1], self.section)
        self.assertEqual(
            upload["expires_after"], {"anchor": "created_at", "seconds": 3600}
        )
        container = self.api.containers.create.call_args.kwargs
        self.assertEqual(container["file_ids"], ["test-file"])
        self.assertEqual(container["network_policy"], {"type": "disabled"})
        self.assertEqual(
            container["expires_after"], {"anchor": "last_active_at", "minutes": 20}
        )
        self.check_cleanup()

    def test_duplicate_labels(self):
        for item in [YEAR, FEET]:
            with (
                self.subTest(item=item),
                self.assertRaisesRegex(ValueError, "exactly once"),
            ):
                crop_year(self.section, Regions(fields=[item, item]))

    def test_wrong_size_label_and_coordinates(self):
        for box in (
            [1, 2, 3],
            [0, 1, 1000, 12],
            [0, 1, 2, -1],
            [1, 2, 3, True],
            [1, 2, 3, "4"],
        ):
            with self.subTest(box=box), self.assertRaises(ValidationError):
                Region(label="year_built", box=box)
        with self.assertRaises(ValidationError):
            Region(label="year", box=YEAR.box)
        with self.assertRaises(ValidationError):
            Regions(fields=[YEAR])

    def test_reversed_collapsed_swapped_and_full_page_boxes(self):
        for box in (
            [90, 99, 5, 120],
            [100, 100, 180, 100],
            [200, 40, 230, 41],
            FEET.box,
            [0, 0, 999, 999],
        ):
            regions = Regions(fields=[FEET, Region(label="year_built", box=box)])
            with self.subTest(box=box), self.assertRaises(ValueError):
                crop_year(self.section, regions)

    def test_pixel_bounds_include_the_last_column_and_row(self):
        edge = Region(label="year_built", box=[0, 0, 999, 999])
        boxes = boxes_in_pixels(Regions(fields=[FEET, edge]), 1570, 265)
        self.assertEqual(boxes["year_built"], (0, 0, 1570, 265))

    def test_no_request_on_changed_form(self):
        with (
            patch.object(Path, "read_bytes", return_value=b"new form"),
            self.assertRaisesRegex(ValueError, "changed"),
        ):
            docs.run(self.api)
        self.api.responses.parse.assert_not_called()
        self.api.files.create.assert_not_called()

    def test_failed_container_creation_deletes_upload(self):
        self.api.containers.create.side_effect = RuntimeError("no container")
        with self.assertRaises(RuntimeError):
            docs.locate(self.api, self.section)
        self.api.files.delete.assert_called_once_with("test-file")
        self.api.containers.delete.assert_not_called()

    def test_failed_request_deletes_both_resources(self):
        self.api.responses.parse.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            docs.locate(self.api, self.section)
        self.check_cleanup()

    def test_container_cleanup_failure_still_deletes_file(self):
        self.api.responses.parse.return_value = response(LOCATIONS)
        self.api.containers.delete.side_effect = RuntimeError("cleanup")
        with self.assertRaisesRegex(RuntimeError, "cleanup"):
            docs.locate(self.api, self.section)
        self.check_cleanup()

    def run_with_cleanup_failure(self, regions):
        self.api.responses.parse.side_effect = [*map(response, ANSWERS[:5]), regions]
        errors, output = io.StringIO(), io.StringIO()
        with (
            patch.object(docs, "OpenAI") as client,
            patch.object(docs, "fixture", return_value=self.section),
            patch.dict(os.environ, {"OPENAI_API_KEY": "unused"}),
            redirect_stderr(errors),
            redirect_stdout(output),
            self.assertRaises(SystemExit) as exit_code,
        ):
            client.return_value.__enter__.return_value = self.api
            docs.main(["--live"])
        self.assertEqual(exit_code.exception.code, 2)
        self.assertEqual(output.getvalue(), "")
        self.assertNotIn("private detail", errors.getvalue())
        self.assertEqual(self.api.responses.parse.call_count, 6)
        self.check_cleanup()
        return errors.getvalue()

    def test_cli_keeps_extraction_error_if_both_deletes_fail(self):
        incomplete = response(LOCATIONS)
        incomplete.status = "incomplete"
        self.api.containers.delete.side_effect = docs.OpenAIError("private detail")
        self.api.files.delete.side_effect = docs.OpenAIError("private detail")
        errors = self.run_with_cleanup_failure(incomplete)
        self.assertIn("No complete Regions result", errors)
        self.assertIn("Container cleanup failed", errors)
        self.assertIn("File cleanup failed", errors)

    def test_cli_fails_if_only_cleanup_failed(self):
        self.api.containers.delete.side_effect = docs.OpenAIError("private detail")
        errors = self.run_with_cleanup_failure(response(LOCATIONS))
        self.assertIn("Container cleanup failed", errors)
        self.assertNotIn("No complete Regions result", errors)
        self.assertNotIn("File cleanup failed", errors)

    def test_cli_requires_file_deletion_confirmation(self):
        self.api.files.delete.return_value.deleted = False
        errors = self.run_with_cleanup_failure(response(LOCATIONS))
        self.assertIn("File cleanup failed", errors)
        self.assertNotIn("Container cleanup failed", errors)

    def test_file_confirmation_must_match_the_upload(self):
        self.api.files.delete.return_value.id = "different-file"
        errors = self.run_with_cleanup_failure(response(None))
        self.assertIn("No complete Regions result", errors)
        self.assertIn("File cleanup failed", errors)

    def test_missing_or_failed_tool_evidence(self):
        for updates in ({"status": "failed"}, {"container_id": "different"}):
            reply = response(LOCATIONS)
            vars(reply.output[0]).update(updates)
            self.api.responses.parse.return_value = reply
            with (
                self.subTest(updates=updates),
                self.assertRaisesRegex(ValueError, "Code Interpreter"),
            ):
                docs.locate(self.api, self.section)

    def test_incomplete_or_refused_response(self):
        for status, answer in (("incomplete", PLAN), ("completed", None)):
            reply = response(answer)
            reply.status = status
            self.api.responses.parse.return_value = reply
            with (
                self.subTest(status=status),
                self.assertRaisesRegex(ValueError, "No complete"),
            ):
                docs.read(self.api, self.section, "test", docs.Plan)

    def test_reject_incorrect_answers_even_if_well_formed(self):
        for index, wrong in [
            (2, PLAN.model_copy(update={"bedroom_2_square_feet": 100})),
            (3, CHART.model_copy(update={"decline_in_millions": 0.05})),
            (6, docs.Year(year_built=2008)),
        ]:
            answers = ANSWERS.copy()
            answers[index] = wrong
            with (
                self.subTest(index=index),
                self.assertRaisesRegex(ValueError, "Check the answers"),
            ):
                docs.check_evidence(*answers[:5], answers[-1])

    def test_paid_calls_require_flag_and_key(self):
        with (
            patch.object(docs, "OpenAI") as client,
            patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
            redirect_stderr(io.StringIO()),
        ):
            for args in ([], ["--live"], ["--li"]):
                with self.assertRaises(SystemExit):
                    docs.main(args)
            client.assert_not_called()


if __name__ == "__main__":
    unittest.main()
