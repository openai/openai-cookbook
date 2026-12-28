# /// script
# requires-python = ">=3.14"
# dependencies = [
#     "openai>=3.72.0",
#     "docker>=7.2.0",
#     "python-dotenv>=1.2.4",
# ]
# ///

"""Run offline with uv run test_document_review.py from this directory.

For a paid run with the bundled sample, follow the README to build the
Docker image, export both API keys, and set RUN_LIVE_DOCUMENTS=1.
"""

import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[4]))
from examples.agents_api.apps.document_review import agent


class BatchTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        base = Path(self.enterContext(TemporaryDirectory()))
        self.inputs = base / "input"
        self.inputs.mkdir()
        self.output = base / "output"
        client = self.enterContext(
            patch.object(agent, "AsyncOpenAI")
        ).return_value.__aenter__.return_value
        self.sessions = client.beta.agents.sessions
        self.session = SimpleNamespace(
            id="session",
            environment=SimpleNamespace(
                type="self_hosted",
                id="env",
                remote_url="https://example.invalid",
            ),
        )
        self.sessions.create = AsyncMock(return_value=self.session)
        self.sessions.retrieve = AsyncMock(return_value=SimpleNamespace(status="idle"))
        self.sessions.delete = AsyncMock()
        self.sessions.stream = MagicMock()
        self.events = self.sessions.stream.return_value.__aenter__.return_value
        self.executor = self.enterContext(patch.object(agent, "start_executor"))
        self.events.__aiter__.return_value = [
            SimpleNamespace(
                type="agent.session.turn.output_text.delta", delta="Reviewed"
            ),
            SimpleNamespace(type="agent.session.idle"),
        ]
        self.enterContext(
            patch.object(agent, "review_activity", AsyncMock(return_value=[]))
        )

    async def test_failed_connection_cleans_up_before_review(self):
        (self.inputs / "contract.txt").write_text("Example contract", encoding="utf-8")
        self.sessions.retrieve.return_value = SimpleNamespace(status="failed")
        with self.assertRaisesRegex(RuntimeError, "failed"):
            await agent.review_documents(self.inputs, self.output)
        self.sessions.stream.assert_not_called()
        self.executor.return_value.remove.assert_called_once_with(force=True)
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_expiry_after_partial_output_fails_and_cleans_up(self):
        (self.inputs / "contract.txt").write_text("Example contract", encoding="utf-8")
        self.events.__aiter__.return_value = [
            SimpleNamespace(
                type="agent.session.turn.output_text.delta", delta="partial"
            ),
            SimpleNamespace(type="agent.session.expired"),
        ]
        with self.assertRaisesRegex(RuntimeError, "session expired"):
            await agent.review_documents(self.inputs, self.output)
        self.executor.return_value.remove.assert_called_once_with(force=True)
        self.sessions.delete.assert_awaited_once_with("session")

    def test_invoice_rejects_incorrect_line_item_total(self):
        report = {
            "document": "invoice.txt",
            "document_type": "invoice",
            "policy_id": "test-policy",
            "decision": "needs_info",
            "amount": "10.00",
            "calculation": {
                "line_items": [{"quantity": 2, "unit_price": "4.50"}],
                "stated_subtotal": "9.00",
                "shipping": "1.00",
                "calculated_total": "10.00",
                "difference": "0.00",
            },
        }
        agent.validate_review(report, "invoice.txt")
        report["calculation"]["line_items"][0]["quantity"] = 3
        with self.assertRaisesRegex(ValueError, "Invoice totals"):
            agent.validate_review(report, "invoice.txt")

    def subtotal_report(self):
        return {
            "document": "invoice.txt",
            "document_type": "invoice",
            "policy_id": "AP-104",
            "decision": "escalated",
            "vendor": "Example Supply",
            "amount": 110,
            "issues": ["Printed subtotal $999 differs from $100 in line items."],
            "recommendation": "Escalate for human review.",
            "calculation": {
                "line_items": [{"quantity": 2, "unit_price": 50}],
                "stated_subtotal": 999,
                "shipping": 10,
                "calculated_total": 110,
                "difference": 0,
            },
        }

    def test_subtotal_discrepancy_requires_escalation(self):
        report = self.subtotal_report()
        for decision in ("ready_for_approval", "needs_info"):
            with self.subTest(decision=decision), self.assertRaises(ValueError):
                agent.validate_review(dict(report, decision=decision), "invoice.txt")
        agent.validate_review(report, "invoice.txt")

    def test_matching_fractional_line_items_can_be_ready(self):
        report = self.subtotal_report()
        report.update(amount=1.65, decision="ready_for_approval", issues=[])
        report["calculation"].update(
            line_items=[
                {"quantity": 3, "unit_price": 0.15},
                {"quantity": 2, "unit_price": "0.10"},
            ],
            stated_subtotal="0.65",
            shipping=1,
            calculated_total=1.65,
        )
        agent.validate_review(report, "invoice.txt")

    def test_escalation_does_not_excuse_bad_arithmetic(self):
        report = self.subtotal_report()
        for total, difference in ((1009, -899), (110, -899)):
            report["calculation"].update(calculated_total=total, difference=difference)
            with (
                self.subTest(total=total),
                self.assertRaisesRegex(ValueError, "Invoice totals"),
            ):
                agent.validate_review(report, "invoice.txt")

    def test_invalid_or_omitted_subtotal_is_a_report_error(self):
        report = self.subtotal_report()
        del report["calculation"]["stated_subtotal"]
        with self.assertRaisesRegex(ValueError, "stated_subtotal"):
            agent.validate_review(report, "invoice.txt")
        for value in ("NaN", "Infinity", "not a number", True):
            report["calculation"]["stated_subtotal"] = value
            with self.subTest(value=value), self.assertRaises(ValueError):
                agent.validate_review(report, "invoice.txt")

    def test_subtotal_discrepancy_survives_json_decoding(self):
        report = self.subtotal_report()
        path = self.inputs / "invoice.json"
        # The default JSON decoder rounds this value to 100.0.
        raw = json.dumps(report).replace(
            '"stated_subtotal": 999', '"stated_subtotal": 100.000000000000001'
        )
        path.write_text(raw, encoding="utf-8")
        loaded = agent.load_review(path, "invoice.txt")
        self.assertEqual(
            loaded["calculation"]["stated_subtotal"], "100.000000000000001"
        )
        path.write_text(
            raw.replace('"escalated"', '"ready_for_approval"'), encoding="utf-8"
        )
        with self.assertRaisesRegex(ValueError, "escalation"):
            agent.load_review(path, "invoice.txt")

    def test_invoice_rejects_overflow_and_rounded_arithmetic(self):
        report = self.subtotal_report()
        for price in ("1e9999999", "50.00000000000000000000000000001"):
            report["calculation"]["line_items"][0]["unit_price"] = price
            with (
                self.subTest(price=price),
                self.assertRaisesRegex(ValueError, "invoice.txt"),
            ):
                agent.validate_review(report, "invoice.txt")

    def test_absent_printed_subtotal_needs_follow_up(self):
        report = self.subtotal_report()
        report["calculation"]["stated_subtotal"] = None
        report["issues"] = ["The invoice has no printed subtotal."]
        report["decision"] = "needs_info"
        agent.validate_review(report, "invoice.txt")
        report["decision"] = "ready_for_approval"
        with self.assertRaises(ValueError):
            agent.validate_review(report, "invoice.txt")

    def test_nonzero_difference_requires_escalation(self):
        report = self.subtotal_report()
        for subtotal in (100, None):
            for difference in (900, -10):
                with self.subTest(subtotal=subtotal, difference=difference):
                    report["calculation"].update(
                        stated_subtotal=subtotal, difference=difference
                    )
                    report.update(
                        amount=110 + difference, issues=["Incorrect amount due."]
                    )
                    agent.validate_review(report, "invoice.txt")
                    for decision in ("needs_info", "ready_for_approval"):
                        with self.assertRaisesRegex(ValueError, "escalation"):
                            agent.validate_review(
                                dict(report, decision=decision), "invoice.txt"
                            )

    async def test_subtotal_discrepancy_preserves_batch_and_activity(self):
        (self.inputs / "invoice.txt").write_text(
            "2 boxes at $50 each\nSubtotal: $999\nShipping: $10\nTotal amount due: $110",
            encoding="utf-8",
        )
        (self.inputs / "contract.txt").write_text(
            "Contract with unlimited liability", encoding="utf-8"
        )
        self.events.__aiter__.return_value = [
            SimpleNamespace(
                type="agent.session.subagent.created", subagent=SimpleNamespace(id=name)
            )
            for name in ("invoice", "contract")
        ] + [SimpleNamespace(type="agent.session.idle")]
        invoice = self.subtotal_report()
        contract = {
            "document": "contract.txt",
            "document_type": "contract",
            "policy_id": "AP-104",
            "decision": "escalated",
            "issues": ["Unlimited liability."],
            "recommendation": "Escalate for human review.",
            "calculation": None,
        }
        container = MagicMock()

        def launch(inputs, output, environment_id, remote_url):
            (output / "contract.json").write_text(
                json.dumps(contract), encoding="utf-8"
            )
            (output / "invoice.json").write_text(json.dumps(invoice), encoding="utf-8")
            (output / "summary.json").write_text(
                json.dumps({"document_count": 2, "reviews": [contract, invoice]}),
                encoding="utf-8",
            )
            return container

        self.executor.side_effect = launch
        result = await agent.review_documents(self.inputs, self.output)
        self.assertEqual(result["status"], "awaiting_approval")
        self.assertEqual([r["report"] for r in result["reviews"]], [contract, invoice])
        self.assertTrue((self.output / "review-activity.json").is_file())
        container.remove.assert_called_once_with(force=True)
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_contract_review_and_cleanup(self):
        (self.inputs / "contract.txt").write_text("Example contract", encoding="utf-8")

        def launch(inputs, output, environment_id, remote_url):
            report = {
                "document": "contract.txt",
                "document_type": "contract",
                "policy_id": "test-policy",
                "decision": "needs_info",
            }
            (output / "contract.json").write_text(json.dumps(report), encoding="utf-8")
            (output / "summary.json").write_text(
                json.dumps({"document_count": 1}), encoding="utf-8"
            )
            return container

        container = MagicMock()
        self.executor.side_effect = launch
        result = await agent.review_documents(self.inputs, self.output)
        self.assertEqual(result["status"], "awaiting_approval")
        self.assertEqual(result["reviews"][0]["document"], "contract.txt")
        self.assertEqual(
            json.loads(
                (self.output / "review-activity.json").read_text(encoding="utf-8")
            ),
            [],
        )
        container.remove.assert_called_once_with(force=True)
        self.sessions.delete.assert_awaited_once_with("session")

    async def test_utf8_reports_and_activity_use_explicit_utf8(self):
        # Keep testing UTF-8 content even on filesystems that can't encode the name.
        document_name = "caf\u00e9.txt"
        try:
            os.fsencode(document_name)
        except UnicodeEncodeError:
            document_name = "cafe.txt"
        note = "Section \u2014 \u20ac100 \u201capproved\u201d"
        (self.inputs / document_name).write_text(note, encoding="utf-8")

        def launch(inputs, output, environment_id, remote_url):
            report = {
                "document": document_name,
                "document_type": "contract",
                "policy_id": "test-policy",
                "decision": "needs_info",
                "notes": note,
            }
            (output / Path(document_name).with_suffix(".json")).write_text(
                json.dumps(report, ensure_ascii=False), encoding="utf-8"
            )
            (output / "summary.json").write_text(
                json.dumps(
                    {"document_count": 1, "recommendation": note},
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            return MagicMock()

        self.executor.side_effect = launch
        activity = [{"command": f"grep '{note}' {document_name}"}]
        original_read_text = Path.read_text
        original_write_text = Path.write_text
        write_encodings: dict[str, str | None] = {}

        def ascii_default_read_text(path, encoding=None, errors=None, newline=None):
            return original_read_text(
                path,
                encoding="ascii" if encoding is None else encoding,
                errors=errors,
                newline=newline,
            )

        def record_write_text(path, data, encoding=None, errors=None, newline=None):
            write_encodings[path.name] = encoding
            return original_write_text(
                path,
                data,
                encoding="ascii" if encoding is None else encoding,
                errors=errors,
                newline=newline,
            )

        with (
            patch.object(agent, "review_activity", AsyncMock(return_value=activity)),
            patch.object(Path, "read_text", ascii_default_read_text),
            patch.object(Path, "write_text", record_write_text),
        ):
            result = await agent.review_documents(self.inputs, self.output)

        self.assertEqual(result["reviews"][0]["report"]["notes"], note)
        self.assertEqual(result["report"]["recommendation"], note)
        self.assertEqual(write_encodings["review-activity.json"], "utf-8")
        self.assertEqual(
            json.loads(
                (self.output / "review-activity.json").read_text(encoding="utf-8")
            ),
            activity,
        )

    async def test_case_variants_cannot_overwrite_reserved_reports(self):
        for name in ("SUMMARY.txt", "Review-Activity.pdf"):
            with self.subTest(name=name):
                document = self.inputs / name
                document.touch()
                with self.assertRaisesRegex(ValueError, "reserved"):
                    await agent.review_documents(self.inputs, self.output)
                document.unlink()
        self.sessions.create.assert_not_called()

    async def test_case_only_report_collision_rejected_before_launch(self):
        (self.inputs / "Contract.txt").touch()
        (self.inputs / "contract.pdf").touch()
        with self.assertRaisesRegex(ValueError, "unique stems"):
            await agent.review_documents(self.inputs, self.output)
        self.sessions.create.assert_not_called()

    async def test_canonically_equivalent_report_names_rejected_before_launch(self):
        for first, second in (
            ("caf\u00e9.txt", "cafe\u0301.pdf"),
            ("\u03b1\u0345\u0301.txt", "\u03b1\u0301\u0345.pdf"),
        ):
            with (
                self.subTest(first=first, second=second),
                TemporaryDirectory() as directory,
            ):
                inputs = Path(directory)
                try:
                    os.fsencode(first)
                    os.fsencode(second)
                except UnicodeEncodeError:
                    self.skipTest("Filename cannot be represented on this filesystem")
                (inputs / first).touch()
                (inputs / second).touch()
                with self.assertRaisesRegex(ValueError, "unique stems"):
                    await agent.review_documents(inputs, self.output)
        self.sessions.create.assert_not_called()
        self.executor.assert_not_called()


@unittest.skipUnless(
    os.getenv("RUN_LIVE_DOCUMENTS") == "1", "requires Docker and paid API access"
)
class LiveTests(unittest.IsolatedAsyncioTestCase):
    async def test_sample_documents(self):
        inputs = Path(__file__).with_name("sample_documents")
        with TemporaryDirectory(dir=inputs.parent) as output:
            result = await agent.review_documents(inputs, Path(output))
            self.assertEqual(
                len(result["reviews"]), sum(p.is_file() for p in inputs.iterdir())
            )
            self.assertEqual(result["status"], "awaiting_approval")


if __name__ == "__main__":
    unittest.main()
