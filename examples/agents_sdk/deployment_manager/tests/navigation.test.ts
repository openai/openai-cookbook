import assert from "node:assert/strict";
import test from "node:test";
import { readUrlState, urlWithPatch } from "../frontend/src/navigation.ts";
import { sessionUrlPatch } from "../frontend/src/runList.ts";

test("old trace links open Traces unless a view is explicit", () => {
  const url = new URL("http://localhost/?trace_id=trace_A&event_id=span_1");
  const state = readUrlState(url);
  assert.equal(state.view, "traces");
  assert.equal(state.eventId, "span_1");
  url.hash = "apps";
  url.searchParams.set("app_id", "alpha");
  url.searchParams.set("tab", "traces");
  assert.equal(readUrlState(url).view, "apps");
  assert.equal(readUrlState(url).appTab, "runs");
});

test("pinning an event and returning to its run preserve the app and time range", () => {
  const session = { id: "alpha:run 1", trace_id: "trace_A" };
  const start = new URL("http://localhost/?app_id=alpha#apps");
  const run = urlWithPatch(start, { appTab: "runs", rangeHours: 168, ...sessionUrlPatch(session) });
  assert.equal(run.searchParams.get("tab"), "traces");
  const pinned = urlWithPatch(run, sessionUrlPatch(session, "span_1"));
  assert.equal(pinned.searchParams.has("session_id"), false);
  assert.equal(pinned.searchParams.get("trace_id"), session.trace_id);
  assert.equal(pinned.searchParams.get("event_id"), "span_1");
  const restored = urlWithPatch(pinned, sessionUrlPatch(session));
  assert.deepEqual(readUrlState(restored), {
    view: "apps",
    appTab: "runs",
    appId: "alpha",
    sessionId: session.id,
    eventId: "",
    traceId: "",
    rangeHours: 168,
  });
});

test("returning to the app list only clears the tab parameter", () => {
  const start = new URL("http://localhost/?tab=traces&app_id=alpha#apps");
  const url = urlWithPatch(start, { appTab: "list", eventId: "list" });
  assert.equal(url.searchParams.has("tab"), false);
  assert.equal(url.searchParams.get("event_id"), "list");
  assert.equal(url.searchParams.get("app_id"), "alpha");
});
