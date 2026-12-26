import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.models import Deployment, Project
from app.timeline import list_sessions
from app.trace_store import TraceStore


class TraceStatusTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = TraceStore(directory / "traces.sqlite3")
        self.project = Project(id="project", name="Project", path=str(directory))
        self.deployment = Deployment(
            id="deployment",
            project_id="project",
            name="Deployment",
            target="local-process",
            data_path=str(directory),
        )

    def record(self, event, recorded_at, payload):
        self.store.ingest(
            {
                "event": event,
                "deployment_id": "deployment",
                "project_id": "project",
                "recorded_at": recorded_at,
                "payload": payload,
            }
        )

    def session(self):
        [session] = list_sessions(self.project, self.deployment, self.store)
        return session

    def test_finished_span_does_not_complete_a_running_trace(self):
        trace = {"object": "trace", "id": "trace_1"}
        self.record("trace_start", "2026-12-24T09:00:00+00:00", trace)
        self.record(
            "span_end",
            "2026-12-24T09:01:00+00:00",
            {
                "object": "trace.span",
                "id": "span_1",
                "trace_id": "trace_1",
                "started_at": "2026-12-24T09:00:30+00:00",
                "ended_at": "2026-12-24T09:01:00+00:00",
                "span_data": {"type": "function", "name": "check_policy"},
            },
        )
        self.assertEqual(self.session().status, "running")
        [summary] = self.store.trace_summaries()
        self.assertIsNone(summary["ended_at"])

        self.record("trace_end", "2026-12-24T09:05:00+00:00", trace)
        self.assertEqual(self.session().status, "completed")
        self.assertEqual(self.session().updated_at, "2026-12-24T09:05:00+00:00")

    def test_received_at_keeps_the_most_recent_session_first(self):
        trace = {"object": "trace", "id": "trace_1"}
        self.record("trace_start", "2026-12-24T10:00:00+00:00", trace)
        self.record(
            "trace_end",
            "2026-12-24T10:02:00+00:00",
            {"object": "trace", "id": "trace_2"},
        )
        self.store.ingest(
            {
                "event": "span_end",
                "deployment_id": self.deployment.id,
                "project_id": self.project.id,
                "received_at": "2026-12-24T10:04:00+00:00",
                "payload": {
                    "object": "trace.span",
                    "id": "span_1",
                    "trace_id": trace["id"],
                    "ended_at": "2026-12-24T10:03:00+00:00",
                },
            }
        )
        session, older = list_sessions(self.project, self.deployment, self.store)
        self.assertEqual((session.trace_id, older.trace_id), ("trace_1", "trace_2"))
        self.assertEqual(session.status, "running")
        self.assertEqual(session.updated_at, "2026-12-24T10:04:00+00:00")

    def test_late_span_does_not_change_when_a_trace_ended(self):
        trace = {"object": "trace", "id": "trace_1"}
        self.record("trace_start", "2026-12-24T10:00:00+00:00", trace)
        self.record("trace_end", "2026-12-24T10:02:00+00:00", trace)
        self.record(
            "span_end",
            "2026-12-24T10:03:00+00:00",
            {
                "object": "trace.span",
                "id": "span_1",
                "trace_id": "trace_1",
                "started_at": "2026-12-24T10:00:30+00:00",
                "ended_at": "2026-12-24T10:01:00+00:00",
                "span_data": {"type": "function", "name": "check_policy"},
            },
        )
        [summary] = self.store.trace_summaries()
        self.assertEqual(summary["ended_at"], "2026-12-24T10:02:00+00:00")
        self.assertEqual(self.session().status, "completed")
        self.assertEqual(self.session().updated_at, "2026-12-24T10:02:00+00:00")
        [span] = self.store.spans_for_trace("trace_1")
        self.assertEqual(span["ended_at"], "2026-12-24T10:01:00+00:00")


if __name__ == "__main__":
    unittest.main()
