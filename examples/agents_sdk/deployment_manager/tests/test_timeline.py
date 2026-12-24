import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.models import Deployment, Project
from app.timeline import list_sessions, timeline_for_session
from app.trace_store import TraceStore


class RepeatedRunTests(unittest.TestCase):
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

    def record(self, event, trace_id, recorded_at, **trace):
        self.store.ingest(
            {
                "event": event,
                "deployment_id": "deployment",
                "project_id": "project",
                "recorded_at": recorded_at,
                "payload": {"object": "trace", "id": trace_id, **trace},
            }
        )

    def test_session_list_and_timeline_use_the_latest_trace(self):
        for run_id, trace in (
            ("chat-1", {"group_id": "chat-1"}),
            ("EXP-1", {"metadata": {"expense_id": "EXP-1"}}),
        ):
            with self.subTest(run_id=run_id):
                first, latest = f"{run_id}-first", f"{run_id}-latest"
                self.record("trace_start", first, "2026-12-24T09:00:00+00:00", **trace)
                self.record("trace_end", first, "2026-12-24T09:01:00+00:00", **trace)
                self.record("trace_start", latest, "2026-12-24T10:00:00+00:00", **trace)

                [session] = [
                    item
                    for item in list_sessions(self.project, self.deployment, self.store)
                    if item.expense_id == run_id
                ]
                [event] = timeline_for_session(
                    self.project, self.deployment, run_id, self.store
                )
                self.assertEqual(session.trace_id, latest)
                self.assertEqual(session.status, "running")
                self.assertEqual(event.metadata["trace_id"], session.trace_id)

    def test_overlapping_turns_use_the_most_recently_updated_trace(self):
        for run_id, trace in (
            ("chat-2", {"group_id": "chat-2"}),
            ("EXP-2", {"metadata": {"expense_id": "EXP-2"}}),
        ):
            with self.subTest(run_id=run_id):
                first, second = f"{run_id}-first", f"{run_id}-second"
                self.record("trace_start", first, "2026-12-24T10:00:00+00:00", **trace)
                self.record("trace_start", second, "2026-12-24T10:02:00+00:00", **trace)
                self.record("trace_end", first, "2026-12-24T10:03:00+00:00", **trace)

                [session] = [
                    item
                    for item in list_sessions(self.project, self.deployment, self.store)
                    if item.expense_id == run_id
                ]
                events = timeline_for_session(
                    self.project, self.deployment, run_id, self.store
                )
                self.assertEqual(session.trace_id, first)
                self.assertEqual(session.status, "completed")
                self.assertEqual(
                    {event.metadata["trace_id"] for event in events}, {first}
                )


if __name__ == "__main__":
    unittest.main()
