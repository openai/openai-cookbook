"""Run offline with uv run --with pydantic python tests/test_run_errors.py."""

import json
import sys
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.models import Deployment, Project
from app.timeline import list_sessions, timeline_for_session
from app.trace_store import TraceStore


class RunErrorCountTests(unittest.TestCase):
    def setUp(self):
        self.data = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = TraceStore(self.data / "traces.sqlite3")
        self.clock = datetime(2026, 12, 24, 9, tzinfo=UTC)
        self.project = Project(id="project", name="Project", path=str(self.data))
        self.deployment = Deployment(
            id="deployment",
            project_id="project",
            name="Deployment",
            target="local-process",
            data_path=str(self.data),
        )

    def record(self, event, payload):
        self.clock += timedelta(seconds=1)
        self.store.ingest(
            {
                "event": event,
                "deployment_id": "deployment",
                "project_id": "project",
                "recorded_at": self.clock.isoformat(),
                "payload": payload,
            }
        )

    def record_run(self, run_id, *span_errors, trace_id=None):
        trace_id = trace_id or f"trace_{run_id}"
        trace = {"object": "trace", "id": trace_id, "group_id": run_id}
        self.record("trace_start", trace)
        for index, error in enumerate(span_errors):
            span = {
                "object": "trace.span",
                "id": f"span_{trace_id}_{index}",
                "trace_id": trace_id,
                "span_data": {"type": "function", "name": "lookup"},
            }
            self.record("span_start", span)
            self.record("span_end", {**span, "error": error})
        self.record("trace_end", trace)

    def assert_error_counts(self, expected):
        sessions = list_sessions(self.project, self.deployment, self.store)
        self.assertEqual({s.expense_id: s.error_count for s in sessions}, expected)
        # The run list must agree with the events the UI shows for that run.
        for run_id, count in expected.items():
            events = timeline_for_session(
                self.project, self.deployment, run_id, self.store
            )
            self.assertEqual(sum(e.level == "error" for e in events), count)

    def test_counts_span_errors_in_captured_traces(self):
        error = {"message": "Max turns exceeded", "data": {"max_turns": 1}}
        self.record_run("clean", None, None)
        self.record_run("broken", None, error, error)
        self.record_run("no-spans")
        self.assert_error_counts({"clean": 0, "broken": 2, "no-spans": 0})

    def test_counts_the_latest_trace_for_a_repeated_run(self):
        error = {"message": "Error in agent run", "data": None}
        self.record_run("fixed", error, trace_id="fixed-1")
        self.record_run("fixed", None, trace_id="fixed-2")
        self.record_run("regressed", None, trace_id="regressed-1")
        self.record_run("regressed", error, error, trace_id="regressed-2")
        self.assert_error_counts({"fixed": 0, "regressed": 2})

    def test_counts_errors_without_a_captured_trace(self):
        events = [
            {"type": "tool", "message": "lookup", "tool_name": "lookup"},
            {"type": "error", "message": "model unavailable"},
        ]
        (self.data / "task_state").mkdir()
        (self.data / "task_state" / "EXP-1.events.jsonl").write_text(
            "\n".join(json.dumps(event) for event in events)
        )
        research_events = [
            {"status": "complete"},
            {"status": "failed"},
            {"status": "error"},
            "malformed",
        ]
        (self.data / "runs.json").write_text(
            json.dumps([{"id": "RUN-1", "events": research_events}])
        )
        self.assert_error_counts({"EXP-1": 1, "RUN-1": 2})

        # A captured trace replaces the file events in both views.
        error = {"message": "Error in agent run", "data": None}
        self.record_run("EXP-1", error, error, error)
        self.record_run("RUN-1", None)
        self.assert_error_counts({"EXP-1": 3, "RUN-1": 0})

    def test_overlapping_tool_calls_keep_the_error_on_the_failed_call(self):
        records = [
            ("tool_called", "first", "lookup called"),
            ("tool_called", "second", "lookup called"),
            ("tool_output", "first", "lookup failed"),
            ("tool_output", "second", "lookup returned"),
            ("tool_called", "third", "lookup called"),
            ("tool_output", "third", "lookup returned"),
        ]
        (self.data / "task_state").mkdir()
        (self.data / "task_state" / "EXP-1.events.jsonl").write_text(
            "\n".join(
                json.dumps(
                    {
                        "type": "tool",
                        "tool_name": "lookup",
                        "event_name": event_name,
                        "call_id": call_id,
                        "message": message,
                    }
                )
                for event_name, call_id, message in records
            )
        )
        events = timeline_for_session(
            self.project, self.deployment, "EXP-1", self.store
        )
        self.assertEqual(
            [(e.metadata["call_id"], e.level) for e in events],
            [("first", "error"), ("second", "info"), ("third", "info")],
        )
        self.assert_error_counts({"EXP-1": 1})
        [session] = list_sessions(self.project, self.deployment, self.store)
        self.assertEqual(session.status, "completed")


if __name__ == "__main__":
    unittest.main()
