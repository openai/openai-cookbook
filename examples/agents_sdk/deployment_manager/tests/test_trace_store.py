import sqlite3
import sys
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from itertools import permutations
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.models import Deployment, Project
from app.timeline import list_sessions, timeline_for_session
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

    def assert_latest_turn(self, trace_id):
        self.assertEqual(self.session().trace_id, trace_id)
        [event] = timeline_for_session(
            self.project, self.deployment, "chat", self.store
        )
        self.assertEqual(event.metadata["trace_id"], trace_id)
        self.assertEqual(self.store.trace_summaries()[0]["trace_id"], trace_id)

    def test_shared_run_uses_event_time_in_every_delivery_order(self):
        first = {"object": "trace", "id": "first", "group_id": "chat"}
        second = dict(first, id="second")
        events = [
            ("trace_start", "2026-12-24T09:00:00Z", first),
            ("trace_start", "2026-12-24T09:01:00Z", second),
            ("trace_end", "2026-12-24T09:02:00Z", first),
            ("trace_end", "2026-12-24T09:03:00Z", second),
        ]
        for order in permutations(range(len(events))):
            with self.subTest(order=order):
                self.store.delete_deployment(self.deployment.id)
                for index in order:
                    self.record(*events[index])
                self.assert_latest_turn("second")
                self.assertEqual(self.session().status, "completed")
                self.record(*events[1])  # Retry the original start after both ends.
                self.assert_latest_turn("second")
                self.assertEqual(
                    self.store.trace_summaries()[0]["updated_at"], events[3][1]
                )

    def test_offsets_and_submillisecond_updates_compare_as_instants(self):
        older = {"object": "trace", "id": "z", "group_id": "chat"}
        newer = dict(older, id="a")
        self.record("trace_start", "2026-12-24T11:00:00+02:00", older)
        latest = "2026-12-24T09:00:00.000001Z"
        self.record("trace_end", latest, newer)
        self.record("trace_end", "2026-12-24T10:00:00+01:00", newer)
        self.assert_latest_turn("a")
        self.assertEqual(self.session().updated_at, latest)
        self.assertEqual(self.store.trace_summaries()[0]["updated_at"], latest)

    def test_span_with_a_legacy_local_start_and_utc_end_is_not_dropped(self):
        local = datetime.fromisoformat("2026-12-24T09:00:00Z").astimezone()
        end = "2026-12-24T09:00:01Z"
        self.record(
            "span_end",
            end,
            {
                "id": "tool",
                "trace_id": "run",
                "started_at": local.replace(tzinfo=None).isoformat(),
                "ended_at": end,
            },
        )
        self.assertEqual(self.session().updated_at, end)
        [event] = timeline_for_session(self.project, self.deployment, "run", self.store)
        self.assertEqual(event.metadata["duration_ms"], 1000)

    def test_equal_instants_break_ties_by_trace_id_in_both_orders(self):
        turns = [("a", "2026-12-24T10:00:00+01:00"), ("b", "2026-12-24T09:00:00Z")]
        for order in permutations(turns):
            with self.subTest(order=order):
                self.store.delete_deployment(self.deployment.id)
                for trace_id, at in order:
                    self.record("trace_start", at, {"id": trace_id, "group_id": "chat"})
                self.assert_latest_turn("b")

    def test_upgrade_recovers_last_update_without_rewriting_callbacks(self):
        turn = {"object": "trace", "id": "a", "group_id": "chat"}
        latest = "2026-12-24T09:02:00Z"
        stale = "2026-12-24T10:00:00+01:00"
        self.record("trace_start", latest, turn)
        self.record("trace_start", "2026-12-24T09:01:00Z", dict(turn, id="b"))
        self.record("trace_start", stale, turn)
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("pragma user_version = 1")
            db.execute(
                "update traces set updated_at = ? where trace_id = 'a'", (stale,)
            )
            before = db.execute("select * from trace_events order by id").fetchall()
        for _ in range(2):
            self.store = TraceStore(self.store.path)
            self.assert_latest_turn("a")
            self.assertEqual(self.session().updated_at, latest)
        with closing(sqlite3.connect(self.store.path)) as db:
            self.assertEqual(
                db.execute("select * from trace_events order by id").fetchall(), before
            )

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
