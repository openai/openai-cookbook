import assert from "node:assert/strict";
import test from "node:test";
import type { TimelineEvent } from "../frontend/src/api.ts";
import { buildTraceTree, eventKeyFromUrlId, eventUrlId, flattenTraceTree } from "../frontend/src/trace.ts";

const parent: TimelineEvent = {
  id: "agent",
  timestamp: "2026-01-01T10:00:00Z",
  source: "agent",
  type: "agent",
  message: "Research",
  level: "info",
  metadata: { span_id: "span_agent" },
};
const child: TimelineEvent = {
  ...parent,
  id: "lookup",
  timestamp: "2026-01-01T10:00:01Z",
  metadata: { span_id: "span_tool", parent_id: "span_agent" },
};

test("nested spans are ordered by start time and keep their original event indices", () => {
  const later = {
    ...child,
    id: "later",
    timestamp: "2026-01-01T10:00:02Z",
    metadata: { span_id: "span_later", parent_id: "span_agent" },
  };
  const tree = buildTraceTree([later, child, parent]);
  const rows = flattenTraceTree(tree, new Set());
  assert.deepEqual(rows.map(({ event, depth, index }) => [event.id, depth, index]), [
    ["agent", 0, 2],
    ["lookup", 1, 1],
    ["later", 1, 0],
  ]);
  const collapsed = flattenTraceTree(tree, new Set(["span_agent"]));
  assert.deepEqual(collapsed.map((row) => row.event), [parent]);
});

test("span links and older event links resolve to the same event after reordering", () => {
  const id = eventUrlId(child, 0);
  assert.equal(id, "span_tool");
  assert.equal(eventKeyFromUrlId([parent, child], id), child.id);
  assert.equal(eventKeyFromUrlId([parent, child], child.id), child.id);
  assert.equal(eventKeyFromUrlId([parent], id), null);
});
