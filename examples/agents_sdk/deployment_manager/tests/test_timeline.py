import json
import sys
import tempfile
import unittest
from pathlib import Path
from runpy import run_module
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.models import Deployment, Project
from app.store import Store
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

    def client(self, *other_deployments):
        manager = Store(Path(self.project.path) / "store.json")
        manager.upsert_project(self.project)
        manager.upsert_deployment(self.deployment)
        for deployment in other_deployments:
            manager.upsert_deployment(deployment)
        with (
            patch("app.store.Store", return_value=manager),
            patch("app.trace_store.TraceStore", return_value=self.store),
        ):
            return run_module("app.main")["app"].test_client()

    def test_session_lists_sort_by_instant_across_offsets_and_deployments(self):
        client = self.client(self.deployment.model_copy(update={"id": "other"}))
        self.record("trace_start", "earlier", "2026-12-24T11:00:00+02:00")
        self.record("trace_start", "later", "2026-12-24T09:01:00Z")
        self.record("trace_start", "unknown", "invalid")
        self.store.ingest(
            {
                "event": "trace_start",
                "deployment_id": "other",
                "received_at": "2026-12-24T04:00:30-05:00",
                "payload": {"object": "trace", "id": "middle"},
            }
        )
        for path, expected in (
            ("/api/sessions", ["later", "middle", "earlier", "unknown"]),
            ("/api/deployments/deployment/sessions", ["later", "earlier", "unknown"]),
        ):
            with self.subTest(path=path):
                rows = client.get(path).json["sessions"]
                self.assertEqual([r["trace_id"] for r in rows], expected)

    def test_link_to_earlier_turn_keeps_card_and_events_together(self):
        client = self.client()
        self.record(
            "trace_start", "first", "2026-12-24T09:00:00+00:00", group_id="chat"
        )
        self.record("trace_end", "first", "2026-12-24T09:01:00+00:00", group_id="chat")
        self.record(
            "trace_start", "second", "2026-12-24T10:00:00+00:00", group_id="chat"
        )
        self.record(
            "trace_start", "other", "2026-12-24T11:00:00+00:00", group_id="first"
        )

        def cards(**params):
            response = client.get("/api/sessions", query_string=params)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.json["sessions"]), 2)
            return {s["expense_id"]: s for s in response.json["sessions"]}

        linked = cards(trace_id="first")
        self.assertEqual(linked["chat"]["trace_id"], "first")
        self.assertEqual(linked["chat"]["status"], "completed")
        self.assertEqual(linked["first"]["trace_id"], "other")
        self.assertEqual(cards()["chat"]["trace_id"], "second")

        # Turn three arrives between the card and timeline requests.
        self.record(
            "trace_start", "third", "2026-12-24T12:00:00+00:00", group_id="chat"
        )
        path = "/api/sessions/deployment/chat/timeline"
        for trace_id in ("first", "second", "third"):
            [event] = client.get(path, query_string={"trace_id": trace_id}).json[
                "events"
            ]
            self.assertEqual(event["metadata"]["trace_id"], trace_id)
        for trace_id in ("missing", "other"):
            [event] = client.get(path, query_string={"trace_id": trace_id}).json[
                "events"
            ]
            self.assertEqual(event["type"], "empty")
        [latest] = client.get(path).json["events"]
        self.assertEqual(latest["metadata"]["trace_id"], "third")

    def test_trace_links_with_file_backed_runs(self):
        data = Path(self.project.path)
        tasks = data / "task_state"
        tasks.mkdir()
        (tasks / "task.events.jsonl").write_text(
            json.dumps({"type": "trace", "trace_id": "file-task"})
        )
        (data / "runs.json").write_text(
            json.dumps([{"id": "research", "trace_id": "file-research"}])
        )
        for key in ("task", "research"):
            with self.subTest(key=key):
                args = (self.project, self.deployment, key, self.store)
                [file_event] = timeline_for_session(
                    *args, expected_trace_id=f"file-{key}"
                )
                self.assertEqual(file_event.metadata["trace_id"], f"file-{key}")
                [missing] = timeline_for_session(*args, expected_trace_id="missing")
                self.assertEqual(missing.type, "empty")

                trace_id = f"captured-{key}"
                self.record(
                    "trace_start", trace_id, "2026-12-24T09:00:00+00:00", group_id=key
                )
                cards = list_sessions(
                    self.project,
                    self.deployment,
                    self.store,
                    preferred_trace_id=trace_id,
                )
                [card] = [item for item in cards if item.expense_id == key]
                self.assertEqual(card.status, "running")
                self.assertEqual(card.trace_id, trace_id)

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
