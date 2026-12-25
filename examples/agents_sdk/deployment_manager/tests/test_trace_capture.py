"""Run with uv run --locked python -m unittest tests.test_trace_capture."""

import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from datetime import datetime
from pathlib import Path
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

from app.models import Deployment, Project
from app.timeline import list_sessions, timeline_for_session
from app.trace_store import TraceStore
from runtime.trace_capture.agents_sdk_trace_capture import ManagerTraceProcessor

START = "2026-12-24T10:00:00+00:00"
TOOL_END = "2026-12-24T10:01:00+00:00"
END = "2026-12-24T10:02:00+00:00"


class TraceCaptureTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.store = TraceStore(root / "traces.sqlite3")
        self.project = Project(id="p", name="Demo", path=str(root))
        self.deployment = Deployment(
            id="d", project_id="p", name="Local", target="local-process"
        )

    def record(self, event, at, **payload):
        self.store.ingest(
            {
                "event": event,
                "deployment_id": self.deployment.id,
                "recorded_at": at,
                "payload": payload,
            }
        )

    def session(self):
        [session] = list_sessions(self.project, self.deployment, self.store)
        return session

    def detail(self, trace_id="trace"):
        [event] = timeline_for_session(
            self.project, self.deployment, trace_id, self.store
        )
        return event.metadata["capture_status"]

    def test_interrupted_trace_and_late_completion(self):
        trace = {"object": "trace", "id": "trace"}
        self.record("trace_start", START, **trace)
        self.assertEqual(self.detail(), "running")
        span = {"object": "trace.span", "trace_id": "trace", "id": "tool"}
        self.record("span_start", START, **span)
        self.assertEqual(self.detail(), "running")
        self.record("span_end", TOOL_END, **span)
        self.assertEqual(self.detail(), "completed")
        self.assertEqual(self.session().status, "running")
        for status in ("stopped", "failed"):
            self.deployment.status = status
            self.assertEqual(self.session().status, "incomplete")
        self.record("trace_end", END, **trace)
        self.assertEqual(self.session().status, "completed")

    def test_trace_end_marks_an_unfinished_span_incomplete_until_its_end_arrives(self):
        self.deployment.status = "running"
        self.deployment.started_at = START
        self.record("trace_start", START, object="trace", id="trace")
        span = {"object": "trace.span", "trace_id": "trace", "id": "tool"}
        self.record("span_start", START, **span)
        self.assertEqual(self.detail(), "running")

        self.record("trace_end", END, object="trace", id="trace")
        self.assertEqual(self.session().status, "completed")
        self.assertEqual(self.detail(), "incomplete")

        self.record("span_end", TOOL_END, **span)
        self.assertEqual(self.detail(), "completed")
        self.assertEqual(self.session().updated_at, END)

    def test_restart_does_not_reopen_interrupted_captures(self):
        self.deployment.status = "running"
        self.deployment.started_at = START
        trace = {"object": "trace", "id": "trace"}
        span = {"object": "trace.span", "trace_id": "trace", "id": "tool"}
        self.record("trace_start", START, **trace)
        self.record("span_start", START, **span)
        self.record("trace_start", START, object="trace", id="root")
        self.record("span_start", START, trace_id="orphan", id="child")
        self.assertEqual(self.detail(), "running")
        self.deployment.status = "stopped"
        self.assertEqual(self.detail(), "incomplete")

        # Restart within the same second, with the launch time in another zone.
        self.deployment.status = "running"
        self.deployment.started_at = "2026-12-24T02:00:00.000001-08:00"
        self.store = TraceStore(self.store.path)
        self.record("span_start", TOOL_END, **span)
        self.record("trace_start", TOOL_END, object="trace", id="new")
        self.record("span_start", TOOL_END, trace_id="new", id="other")
        expected = {
            "trace": "incomplete",
            "root": "incomplete",
            "orphan": "incomplete",
            "new": "running",
        }
        sessions = list_sessions(self.project, self.deployment, self.store)
        self.assertEqual({s.trace_id: s.status for s in sessions}, expected)
        for trace_id, status in expected.items():
            self.assertEqual(self.detail(trace_id), status)

        self.record("trace_end", END, **trace)
        sessions = list_sessions(self.project, self.deployment, self.store)
        self.assertEqual({s.trace_id: s.status for s in sessions}["trace"], "completed")
        self.assertEqual(self.detail(), "incomplete")
        self.record("span_end", END, **span)
        self.assertEqual(self.detail(), "completed")

    def test_legacy_local_launch_time_and_unknown_clock(self):
        self.record("trace_start", START, object="trace", id="trace")
        self.deployment.status = "running"
        local = datetime.fromisoformat(TOOL_END).astimezone().replace(tzinfo=None)
        self.deployment.started_at = local.isoformat()
        self.assertEqual(self.session().status, "incomplete")
        self.deployment.started_at = "unknown"
        self.assertEqual(self.session().status, "running")

    def test_delayed_start_keeps_the_finished_span_and_error(self):
        span = {"id": "tool", "trace_id": "trace", "started_at": START}
        # These span callbacks omit the object discriminator.
        finished = dict(span, ended_at=TOOL_END, error={"message": "failed"})
        self.record("span_end", TOOL_END, **finished)
        self.record("span_start", END, **span)
        self.assertEqual(self.session().status, "running")
        self.assertEqual(self.session().error_count, 1)
        self.assertEqual(self.store.spans_for_trace("trace"), [finished])

    def test_explicit_trace_end_matches_session_time(self):
        self.record("trace_end", END, object="trace", id="trace", ended_at=TOOL_END)
        [summary] = self.store.trace_summaries()
        self.assertEqual(summary["ended_at"], TOOL_END)
        self.assertEqual(self.session().updated_at, TOOL_END)

    def test_upgrade_repairs_only_ends_attributed_to_spans(self):
        for name in ("open", "closed", "unrelated"):
            self.record("trace_start", START, object="trace", id=name)
            if name == "closed":
                self.record("trace_end", END, object="trace", id=name)
            if name != "unrelated":
                self.record(
                    "span_end",
                    END,
                    object="trace.span",
                    id=f"{name}_tool",
                    trace_id=name,
                    ended_at=TOOL_END,
                )
        # Reproduce the cached end times from before the fix, keeping the raw log.
        with closing(sqlite3.connect(self.store.path)) as db, db:
            db.execute("pragma user_version = 0")
            db.execute("update traces set ended_at = ?", (TOOL_END,))
        for _ in range(2):
            store = TraceStore(self.store.path)
            ends = {r["trace_id"]: r["ended_at"] for r in store.trace_summaries()}
            self.assertEqual(ends, {"open": None, "closed": END, "unrelated": TOOL_END})
            self.assertEqual(
                len(store.traces_for_deployment("d")["closed"]["records"]), 3
            )


class DeliveryTests(unittest.TestCase):
    def setUp(self):
        with patch("threading.Thread.start"):
            self.processor = ManagerTraceProcessor(
                endpoint="http://localhost/api/traces/ingest",
                deployment_id="d",
                project_id="p",
            )
        self.processor._opener = MagicMock()
        self.send = self.processor._opener.open
        self.enterContext(patch("time.sleep"))

    def test_transient_failures_retry_the_original_trace_end(self):
        record = {"event": "trace_end", "recorded_at": END}
        self.send.side_effect = [
            HTTPError(self.processor.endpoint, 503, "Unavailable", {}, None),
            TimeoutError(),
            MagicMock(),
        ]
        self.processor._post(record)
        self.assertEqual(self.send.call_count, 3)
        for call in self.send.call_args_list:
            self.assertEqual(json.loads(call.args[0].data), record)

    def test_retries_are_bounded_and_only_for_transient_trace_end_failures(self):
        self.send.side_effect = TimeoutError()
        self.processor._post({"event": "trace_end"})
        self.assertEqual(self.send.call_count, 3)
        self.send.reset_mock()
        self.processor._post({"event": "span_end"})
        self.assertEqual(self.send.call_count, 1)
        self.send.reset_mock()
        self.send.side_effect = HTTPError(
            self.processor.endpoint, 400, "Bad request", {}, None
        )
        self.processor._post({"event": "trace_end"})
        self.assertEqual(self.send.call_count, 1)
