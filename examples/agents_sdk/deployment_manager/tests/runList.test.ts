import assert from "node:assert/strict";
import test from "node:test";
import { errorLabel, eventStatus, runList, sessionUrlPatch } from "../frontend/src/runList.ts";

const clean = { id: "clean", error_count: 0 };
const recent = { id: "recent", error_count: 1 };
const older = { id: "older", error_count: 12 };
const sessions = [clean, recent, older];

test("the unfiltered list follows API order and defaults to the first run", () => {
  const reordered = [older, clean, recent];
  assert.deepEqual(runList(reordered, null, false), {
    sessions: reordered,
    selectedSession: older,
    errorRunCount: 2,
  });
  assert.deepEqual(runList([], older.id, false), {
    sessions: [],
    selectedSession: null,
    errorRunCount: 0,
  });
});

test("event links keep trace IDs from older captures", () => {
  for (const fields of [{ traceId: "trace_A" }, { metadata: { trace_id: "trace_A" } }]) {
    const session = { ...clean, ...fields };
    const link = sessionUrlPatch(session, "span_1");
    assert.equal(link.traceId, "trace_A");
    assert.equal(runList([session], null, false, link).selectedSession, session);
  }
});

test("a trace link never falls back to the previous run or a different deployment", () => {
  const other = { ...clean, id: "second:other", trace_id: "trace_C" };
  const pinned = { ...clean, id: "first:chat", trace_id: "trace_A" };
  const runs = [other, pinned];
  assert.equal(runList(runs, other.id, false, { traceId: "trace_A" }).selectedSession, pinned);
  const missing = runList(runs, other.id, false, { traceId: "missing", sessionId: other.id });
  assert.equal(missing.selectedSession, null);
  assert.deepEqual(missing.sessions, runs);
});

test("stale and ambiguous links cannot select a different deployment", () => {
  const first = { ...clean, id: "first:chat", expense_id: "chat", trace_id: "duplicate" };
  const other = { ...clean, id: "second:chat", expense_id: "chat", trace_id: "duplicate" };
  const runs = [first, other];
  for (const link of [{ sessionId: "removed:chat" }, { sessionId: "chat" }, { traceId: "duplicate" }]) {
    assert.equal(runList(runs, first.id, false, link).selectedSession, null);
  }
  assert.equal(runList(runs, first.id, false, { sessionId: other.id }).selectedSession, other);
  assert.equal(runList([first], null, false, { sessionId: "chat" }).selectedSession, first);
});

test("a run link follows the latest turn while an event link keeps its trace", () => {
  const first = { ...clean, id: "first:chat", trace_id: "trace_A" };
  const second = { ...first, trace_id: "trace_B" };
  assert.deepEqual(sessionUrlPatch(first), sessionUrlPatch(second));
  assert.equal(sessionUrlPatch(first).sessionId, first.id);
  assert.deepEqual(sessionUrlPatch(first, "span_1"), {
    traceId: "trace_A", sessionId: null, eventId: "span_1",
  });
  assert.equal(sessionUrlPatch(clean, "file-event").sessionId, clean.id);
});

test("a clean selection moves to the most recent matching run", () => {
  assert.deepEqual(runList(sessions, clean.id, true), {
    sessions: [recent, older],
    selectedSession: recent,
    errorRunCount: 2,
  });
});

test("refresh keeps a matching selection and moves on after a clean retry", () => {
  assert.equal(runList(sessions, older.id, true).selectedSession, older);
  const retry = { ...older, error_count: 0 };
  const refreshed = runList([retry, clean, recent], older.id, true);
  assert.deepEqual(refreshed.sessions, [recent]);
  assert.equal(refreshed.selectedSession, recent);
});

test("no matches clears the selection until filtering is turned off", () => {
  const filtered = runList([clean], clean.id, true);
  assert.deepEqual(filtered.sessions, []);
  assert.equal(filtered.selectedSession, null);
  assert.equal(runList([clean], null, false).selectedSession, clean);
});

test("a clean run can be opened after clearing the filter", () => {
  const all = runList(sessions, clean.id, false);
  assert.equal(all.selectedSession, clean);
  assert.deepEqual(all.sessions, sessions);
});

test("chart and cards use the same singular and plural error labels", () => {
  assert.equal(errorLabel(1), "1 error");
  assert.equal(errorLabel(12), "12 errors");
});

test("event details distinguish open spans, interrupted captures and errors", () => {
  const open = { metadata: { capture_status: "running" } };
  assert.equal(eventStatus(open), "Running");
  assert.equal(eventStatus({ ...open, level: "error" }), "Error");
  assert.equal(eventStatus({ metadata: { capture_status: "incomplete" } }), "Incomplete");
  assert.equal(eventStatus({ metadata: { capture_status: "completed" } }), "Complete");
  assert.equal(eventStatus({ level: "info" }), "Complete");
});
