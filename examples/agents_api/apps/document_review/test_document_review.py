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

    async def test_expiry_after_partial_output_fails_and_cleans_up(self):
        (self.inputs / "contract.txt").write_text("Example contract")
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
                "shipping": "1.00",
                "calculated_total": "10.00",
                "difference": "0.00",
            },
        }
        agent.validate_review(report, "invoice.txt")
        report["calculation"]["line_items"][0]["quantity"] = 3
        with self.assertRaisesRegex(ValueError, "Invoice totals"):
            agent.validate_review(report, "invoice.txt")

    async def test_contract_review_and_cleanup(self):
        (self.inputs / "contract.txt").write_text("Example contract")

        def launch(inputs, output, environment_id, remote_url):
            report = {
                "document": "contract.txt",
                "document_type": "contract",
                "policy_id": "test-policy",
                "decision": "needs_info",
            }
            (output / "contract.json").write_text(json.dumps(report))
            (output / "summary.json").write_text(json.dumps({"document_count": 1}))
            return container

        container = MagicMock()
        self.executor.side_effect = launch
        result = await agent.review_documents(self.inputs, self.output)
        self.assertEqual(result["status"], "awaiting_approval")
        self.assertEqual(result["reviews"][0]["document"], "contract.txt")
        self.assertEqual(
            json.loads((self.output / "review-activity.json").read_text()), []
        )
        container.remove.assert_called_once_with(force=True)
        self.sessions.delete.assert_awaited_once_with("session")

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
