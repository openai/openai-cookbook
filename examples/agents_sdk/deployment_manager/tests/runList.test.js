import assert from "node:assert/strict";
import test from "node:test";
import { errorLabel, eventStatus, runList } from "../frontend/src/runList.js";

const clean = { id: "clean", error_count: 0 };
const recent = { id: "recent", error_count: 1 };
const older = { id: "older", error_count: 12 };
const sessions = [clean, recent, older];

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
