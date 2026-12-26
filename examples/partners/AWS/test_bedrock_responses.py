import io
import json
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

import bedrock_responses as tour


class TourTests(unittest.TestCase):
    def test_dispatch_only_known_tools(self):
        call = {
            "name": "get_order_status",
            "call_id": "c1",
            "arguments": '{"order_id":"ORDER-8831"}',
        }
        reply = tour.dispatch_tool_call(call)
        self.assertEqual(reply["call_id"], "c1")
        self.assertEqual(json.loads(reply["output"])["status"], "delayed")
        with self.assertRaises(ValueError):
            tour.dispatch_tool_call(dict(call, name="issue_refund"))

    def test_bad_ticket(self):
        with self.assertRaises(ValueError):
            tour.validate_support_triage(
                {"ticket_id": "unknown", "required_actions": ["one", "two"]}
            )

    def test_no_off_host_credentials(self):
        with (
            patch.dict(
                os.environ,
                {
                    "BEDROCK_BASE_URL": "https://example.org",
                    "AWS_BEARER_TOKEN_BEDROCK": "fake",
                },
            ),
            patch.object(tour, "OpenAI") as sdk,
            self.assertRaises(ValueError),
        ):
            tour.run_live()
        sdk.assert_not_called()

    def test_preflight_stops_before_paid_tour_and_closes_clients(self):
        output = io.StringIO()
        with (
            patch.dict(
                os.environ, {"AWS_BEARER_TOKEN_BEDROCK": "fake-token"}, clear=True
            ),
            patch.object(tour, "OpenAI") as sdk,
            patch.object(tour.requests, "Session") as http,
            redirect_stdout(output),
        ):
            sdk.return_value.responses.create.side_effect = RuntimeError(
                "rejected fake-token"
            )
            with self.assertRaisesRegex(SystemExit, "preflight failed"):
                tour.run_live()
            sdk.return_value.responses.create.assert_called_once()
            self.assertFalse(
                sdk.return_value.responses.create.call_args.kwargs["store"]
            )
            http.return_value.request.assert_not_called()
            http.return_value.close.assert_called_once()
            sdk.return_value.close.assert_called_once()
            self.assertNotIn("fake-token", output.getvalue())

    def test_pdf_extraction_requires_correct_and_nonempty_fields(self):
        transcript = {
            "ticket_id": "TICKET-7429",
            "customer": "Maya Chen",
            "order_id": "ORDER-8831",
            "product": "Standing desk replacement",
            "issue": "Delayed replacement",
            "requested_resolution": "Supervisor callback",
            "policy_options": ["Expedited replacement", "15% concession"],
        }
        cases = [
            (json.dumps(transcript), "pass"),
            (json.dumps(dict(transcript, order_id="other")), "warn"),
            (json.dumps(dict(transcript, issue=None)), "warn"),
            (json.dumps(dict(transcript, requested_resolution="")), "warn"),
            (json.dumps(dict(transcript, policy_options=[])), "warn"),
            (json.dumps(dict(tour.TRANSCRIPT_FIELDS)), "warn"),
            ("[]", "warn"),
            ("invalid", "warn"),
        ]
        for text, expected in cases:
            with (
                self.subTest(text=text),
                patch.object(tour, "RESULTS_SUMMARY", []),
                patch.object(tour, "EXAMPLE_RESPONSES", []),
                redirect_stdout(io.StringIO()),
            ):
                tour.check_transcript(text)
                (check,) = tour.RESULTS_SUMMARY
                self.assertEqual(check["name"], "Direct file inputs")
                self.assertEqual(check["status"], expected)

    def test_pdf_pointer(self):
        pdf = tour.make_simple_pdf(["invoice (corrected)"])
        start = int(pdf.split(b"startxref\n")[1].splitlines()[0])
        self.assertTrue(pdf[start:].startswith(b"xref"))


if __name__ == "__main__":
    unittest.main()
