import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from pydantic import ValidationError

import live
import schemaflow
from contract import (
    CHANGE,
    HERE,
    IMPACT,
    MODEL,
    PLAN,
    Change,
    Plan,
    require_match,
    write_bundle,
)


class ContractTests(unittest.TestCase):
    def test_block_reordered_or_extra_operations(self):
        for steps in (
            list(reversed(PLAN.steps)),
            PLAN.steps[:-1],
            [*PLAN.steps, "backfill"],
        ):
            with self.assertRaises(ValueError):
                require_match(Plan(steps=steps), PLAN)
        with self.assertRaises(ValidationError):
            Plan(steps=["commit"])

    def test_reject_relaxed_filters_and_unexpected_fields(self):
        for change in (
            {"index_columns": ["LOYALTY_TIER", "CUSTOMER_ID"]},
            {"nullable": False},
            {"only_current": False},
            {"unique_index": True},
            {"data_type": "TEXT"},
            {"target_table": "unexpected; SELECT 1"},
            {"sql": "SELECT 1"},
            {"nullable": "true"},
        ):
            with self.assertRaises(ValueError), tempfile.TemporaryDirectory() as folder:
                output = Path(folder) / "unsafe"
                try:
                    write_bundle(
                        output,
                        Change.model_validate(CHANGE.model_dump() | change),
                        IMPACT,
                        PLAN,
                        [],
                    )
                finally:
                    self.assertFalse(output.exists())

    def test_impact_cannot_drop_a_dependency(self):
        with self.assertRaises(ValueError):
            require_match(
                IMPACT.model_copy(update={"downstream": IMPACT.downstream[:1]}), IMPACT
            )

    def test_demo_creates_a_review_without_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "review"
            with (
                patch.dict(os.environ, {"OPENAI_API_KEY": ""}),
                patch("sys.argv", ["schemaflow.py", "--out", str(path)]),
                patch("live.run_live") as paid,
                redirect_stdout(io.StringIO()),
            ):
                schemaflow.main()
            paid.assert_not_called()
            self.assertEqual(
                (path / "review.sql").read_bytes(),
                (HERE / "rehearsal.sql").read_bytes(),
            )
            self.assertTrue(
                (path / "review.sql").read_text().strip().endswith("ROLLBACK;")
            )
            report = json.loads((path / "review.json").read_text())
            self.assertEqual(report["source"], "fixture")
            self.assertEqual(report["agent_tokens"], [])
            self.assertEqual(report["plan"], PLAN.model_dump())
            self.assertEqual(report["impact"], IMPACT.model_dump())
            self.assertEqual(report["change"], CHANGE.model_dump())

    def test_no_live_calls_after_a_preflight_rejection(self):
        with tempfile.TemporaryDirectory() as tmp:
            for flag, dest, key in [
                ("--live", Path(tmp), "unused"),
                ("--l", Path(tmp) / "new", "unused"),
                ("--live", Path(tmp) / "new", ""),
            ]:
                with (
                    patch("sys.argv", ["schemaflow.py", flag, "--out", str(dest)]),
                    patch.dict(os.environ, {"OPENAI_API_KEY": key}),
                    patch("live.run_live") as paid,
                    redirect_stderr(io.StringIO()),
                    self.assertRaises(SystemExit),
                ):
                    schemaflow.main()
                paid.assert_not_called()

    def test_live_errors_stay_private(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch(
                "sys.argv",
                ["schemaflow.py", "--live", "--out", str(Path(tmp) / "review")],
            ),
            patch.dict(os.environ, {"OPENAI_API_KEY": "unused"}),
            patch("live.run_live", side_effect=RuntimeError("private test detail")),
            self.assertRaises(SystemExit) as error,
        ):
            schemaflow.main()
        self.assertNotIn("private", str(error.exception))


def client():
    api = Mock()
    api.files.create = AsyncMock(return_value=SimpleNamespace(id="document"))
    api.files.delete = AsyncMock(return_value=SimpleNamespace(deleted=True))
    api.vector_stores.create = AsyncMock(return_value=SimpleNamespace(id="index"))
    api.vector_stores.delete = AsyncMock(return_value=SimpleNamespace(deleted=True))
    api.vector_stores.files.create = AsyncMock(
        return_value=SimpleNamespace(status="completed")
    )
    api.vector_stores.search = AsyncMock(
        return_value=SimpleNamespace(
            data=[
                SimpleNamespace(
                    file_id="document",
                    content=[
                        SimpleNamespace(
                            type="text", text=" -> ".join(IMPACT.downstream)
                        )
                    ],
                )
            ]
        )
    )
    return api


class SearchTests(unittest.IsolatedAsyncioTestCase):
    async def test_upload_is_pinned(self):
        api = client()
        with patch.object(live, "PDF_SHA256", "wrong"), self.assertRaises(ValueError):
            await live.retrieve_mapping(api)
        api.files.create.assert_not_called()

    async def test_retrieval_cleans_up_and_also_sets_expiry(self):
        api = client()
        result = await live.retrieve_mapping(api)
        self.assertIn("CORE.VW_CUSTOMER_PROFILE", result)
        self.assertEqual(
            api.files.create.call_args.kwargs["expires_after"]["seconds"], 3600
        )
        self.assertEqual(
            api.vector_stores.create.call_args.kwargs["expires_after"]["days"], 1
        )
        api.vector_stores.delete.assert_awaited_once_with("index")
        api.files.delete.assert_awaited_once_with("document")

    async def test_failed_index_creation_still_removes_file(self):
        api = client()
        api.vector_stores.create.side_effect = RuntimeError()
        with self.assertRaises(RuntimeError):
            await live.retrieve_mapping(api)
        api.files.delete.assert_awaited_once_with("document")

    async def test_index_failure_still_attempts_both_deletions(self):
        api = client()
        api.vector_stores.files.create.return_value.status = "failed"
        with self.assertRaises(ValueError):
            await live.retrieve_mapping(api)
        api.vector_stores.delete.assert_awaited_once()
        api.files.delete.assert_awaited_once()
        api.vector_stores.search.assert_not_called()

    async def test_ignore_a_hit_from_an_unrelated_file(self):
        api = client()
        api.vector_stores.search.return_value.data[0].file_id = "another-document"
        with (
            patch("live.asyncio.sleep", side_effect=TimeoutError),
            self.assertRaises(TimeoutError),
        ):
            await live.retrieve_mapping(api)
        api.vector_stores.delete.assert_awaited_once()
        api.files.delete.assert_awaited_once()

    async def test_delete_failure_is_visible_and_still_removes_file(self):
        api = client()
        api.vector_stores.delete.return_value.deleted = False
        with self.assertRaisesRegex(RuntimeError, "cleanup"):
            await live.retrieve_mapping(api)
        api.files.delete.assert_awaited_once_with("document")


class AgentTests(unittest.IsolatedAsyncioTestCase):
    async def test_drift_stops_before_upload(self):
        api = client()
        with (
            patch("live.Runner.run", return_value=SimpleNamespace(final_output=None)),
            self.assertRaises(ValueError),
        ):
            await live.propose(api)
        api.files.create.assert_not_called()

    async def test_all_stages_are_typed_and_tracing_is_off(self):
        api = client()

        def reply(item):
            return SimpleNamespace(
                final_output=item,
                context_wrapper=SimpleNamespace(usage=SimpleNamespace(total_tokens=12)),
            )

        with patch(
            "live.Runner.run", side_effect=[reply(x) for x in (CHANGE, IMPACT, PLAN)]
        ) as runner:
            *proposal, tokens = await live.propose(api)
        self.assertEqual(proposal, [CHANGE, IMPACT, PLAN])
        self.assertEqual(tokens, [12, 12, 12])
        for call in runner.await_args_list:
            agent = call.args[0]
            self.assertEqual(agent.model.model, MODEL)
            self.assertFalse(agent.model_settings.store)
            self.assertTrue(call.kwargs["run_config"].tracing_disabled)
            self.assertEqual(call.kwargs["max_turns"], 1)
        self.assertIn("CORE.VW_CUSTOMER_PROFILE", runner.await_args_list[1].args[1])


if __name__ == "__main__":
    unittest.main()
