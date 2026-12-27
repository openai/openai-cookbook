import type { SessionInfo, TimelineEvent } from "./api.ts";

export function eventUrlId(event: TimelineEvent, index: number) {
  return traceSpanId(event) || event?.id || eventKey(event, index);
}

export function eventKeyFromUrlId(events: TimelineEvent[], eventId?: string) {
  if (!eventId) return null;
  for (let index = 0; index < events.length; index += 1) {
    const event = events[index];
    if ([eventUrlId(event, index), event?.id, traceSpanId(event)].filter(Boolean).includes(eventId)) {
      return eventKey(event, index);
    }
  }
  return null;
}

interface TraceNode {
  id: string;
  parentId: string;
  event: TimelineEvent;
  index: number;
  depth: number;
  sortTime: number;
  children: TraceNode[];
}

export function buildTraceTree(events: TimelineEvent[]) {
  const nodes: TraceNode[] = [];
  const nodesById = new Map<string, TraceNode>();
  events.forEach((event, index) => {
    const baseId = traceSpanId(event) || eventKey(event, index);
    const id = nodesById.has(baseId) ? `${baseId}-${index}` : baseId;
    const node = {
      id,
      parentId: traceParentSpanId(event),
      event,
      index,
      depth: 0,
      sortTime: traceEventTimeMs(event),
      children: [],
    };
    nodes.push(node);
    nodesById.set(id, node);
  });

  const roots: TraceNode[] = [];
  nodes.forEach((node) => {
    const parent = node.parentId ? nodesById.get(node.parentId) : null;
    if (parent && parent.id !== node.id) {
      parent.children.push(node);
    } else {
      roots.push(node);
    }
  });

  function sortAndDepth(items: TraceNode[], depth: number) {
    items.sort(compareTraceNodes);
    items.forEach((node) => {
      node.depth = depth;
      sortAndDepth(node.children, depth + 1);
    });
  }

  sortAndDepth(roots, 0);
  return roots;
}

export function flattenTraceTree(nodes: TraceNode[], collapsedTraceNodes: Set<string>) {
  const rows: Array<Pick<TraceNode, "event" | "index" | "depth"> & {
    nodeId: string;
    hasChildren: boolean;
    childCount: number;
    collapsed: boolean;
  }> = [];
  function visit(node: TraceNode) {
    const collapsed = collapsedTraceNodes.has(node.id);
    rows.push({
      event: node.event,
      index: node.index,
      depth: node.depth,
      hasChildren: node.children.length > 0,
      childCount: node.children.length,
      nodeId: node.id,
      collapsed,
    });
    if (!collapsed) {
      node.children.forEach(visit);
    }
  }
  nodes.forEach(visit);
  return rows;
}

function compareTraceNodes(left: TraceNode, right: TraceNode) {
  if (Number.isFinite(left.sortTime) && Number.isFinite(right.sortTime) && left.sortTime !== right.sortTime) {
    return left.sortTime - right.sortTime;
  }
  return left.index - right.index;
}

function traceSpanId(event: TimelineEvent) {
  const metadata = event?.metadata || {};
  return firstNonEmptyString([
    metadata.span_id,
    metadata.spanId,
    event?.span_id,
    event?.spanId,
    event?.id,
  ]);
}

function traceParentSpanId(event: TimelineEvent) {
  const metadata = event?.metadata || {};
  return firstNonEmptyString([
    metadata.parent_id,
    metadata.parentId,
    event?.parent_id,
    event?.parentId,
  ]);
}

function traceEventTimeMs(event: TimelineEvent) {
  const metadata = event?.metadata || {};
  for (const value of [metadata.started_at, event?.timestamp, metadata.ended_at]) {
    const parsed = Date.parse(value || "");
    if (Number.isFinite(parsed)) return parsed;
  }
  return Number.NaN;
}

export function buildSpanTiming(events: TimelineEvent[]) {
  const spans = events.map((event, index) => {
    const started = traceEventTimeMs(event);
    const durationMs = traceDurationMs(event);
    const ended = Number.isFinite(started) ? started + Math.max(1, durationMs) : Number.NaN;
    return {
      key: eventKey(event, index),
      started,
      ended,
      durationMs,
    };
  });
  const timedSpans = spans.filter((span) => Number.isFinite(span.started));
  if (!timedSpans.length) {
    return new Map(spans.map((span) => [span.key, { left: 0, width: 1, durationMs: span.durationMs }]));
  }
  const start = Math.min(...timedSpans.map((span) => span.started));
  const end = Math.max(...timedSpans.map((span) => (Number.isFinite(span.ended) ? span.ended : span.started + 1)));
  const range = Math.max(1, end - start);
  return new Map(
    spans.map((span) => {
      if (!Number.isFinite(span.started)) {
        return [span.key, { left: 0, width: 1, durationMs: span.durationMs }];
      }
      const left = clamp(((span.started - start) / range) * 100, 0, 99.2);
      const width = clamp((Math.max(1, span.durationMs) / range) * 100, 0.8, 100 - left);
      return [span.key, { left, width, durationMs: span.durationMs }];
    }),
  );
}

export function defaultSpanTiming(event: TimelineEvent) {
  return { left: 0, width: 1, durationMs: traceDurationMs(event) };
}

function traceDurationMs(event: TimelineEvent) {
  const metadata = event?.metadata || {};
  const explicitDuration = Number(metadata.duration_ms ?? metadata.durationMs ?? event?.duration_ms ?? event?.durationMs);
  if (Number.isFinite(explicitDuration)) return Math.max(0, explicitDuration);
  const started = Date.parse(metadata.started_at || event?.timestamp || "");
  const ended = Date.parse(metadata.ended_at || "");
  if (Number.isFinite(started) && Number.isFinite(ended)) return Math.max(0, ended - started);
  return 0;
}

export function formatSpanDuration(durationMs: number) {
  const value = Number(durationMs);
  if (!Number.isFinite(value)) return "0 ms";
  const ms = Math.max(0, value);
  if (ms >= 1000) return `${(ms / 1000).toFixed(2)} s`;
  return `${Math.round(ms).toLocaleString()} ms`;
}

export function spanRowTitle(event: TimelineEvent) {
  const spanData = event?.metadata?.span_data || {};
  const spanType = String(spanData.type || "").toLowerCase();
  if (spanType === "agent" && spanData.name) return spanData.name;
  if (spanType === "response") return event?.message || "response";
  if (spanType === "handoff" && spanData.to_agent) return `Handoff > ${spanData.to_agent}`;
  if (spanType === "function" && spanData.name) return spanData.name;
  if (spanData.name) return spanData.name;
  if (spanData.data?.sdk_span_type) return spanData.data.sdk_span_type;
  return eventTitle(event);
}

function clamp(value: number, min: number, max: number) {
  return Math.min(max, Math.max(min, value));
}

function firstNonEmptyString(values: (string | null | undefined)[]) {
  return values.find((value) => typeof value === "string" && value.trim()) || "";
}

export function eventKey(event: TimelineEvent, index: number) {
  return event?.id || `${event?.timestamp || "event"}-${event?.source || "source"}-${event?.type || "type"}-${index}`;
}

export function eventTitle(event: TimelineEvent) {
  const source = traceLabel(event.source);
  const type = titleCase(String(event.type || "event").replaceAll("_", " "));
  if (!event.source) return type;
  if (!event.type) return source;
  return `${source}: ${type}`;
}

export function findTraceId(selectedSession: SessionInfo | null, traceEvents: TimelineEvent[]) {
  const candidates = [
    selectedSession?.trace_id,
    selectedSession?.traceId,
    selectedSession?.metadata?.trace_id,
    selectedSession?.metadata?.traceId,
  ];
  for (const event of traceEvents) {
    candidates.push(event.trace_id, event.traceId, event.metadata?.trace_id, event.metadata?.traceId);
  }
  return firstNonEmptyString(candidates);
}

export function traceClass(event: TimelineEvent) {
  if (event.level === "error") return "trace-error";
  const eventType = String(event.type || "").toLowerCase();
  const eventMessage = String(event.message || "").toLowerCase();
  const spanType = String(event?.metadata?.span_data?.type || "").toLowerCase();
  if (spanType === "agent") return "trace-agent";
  if (spanType === "response") return "trace-platform";
  if (spanType === "function" || spanType === "handoff") return "trace-tool";
  if (spanType === "custom" || spanType === "task" || spanType === "turn") return "trace-orchestrator";
  if (event.source === "trace") return "trace-platform";
  if (event.source === "agent" && eventType === "response") return "trace-platform";
  if (event.source === "agent" && /search|browser|tool|exec|command|scrape|read|write/.test(`${eventType} ${eventMessage}`)) {
    return "trace-tool";
  }
  if (event.source === "agent") return "trace-agent";
  if (event.source === "tool") return "trace-tool";
  if (event.source === "approval") return "trace-platform";
  if (event.source === "sandbox") return "trace-sandbox";
  if (event.source === "orchestrator") return "trace-orchestrator";
  if (event.type === "decision") return "trace-decision";
  if (event.source === "session") return "trace-orchestrator";
  return "trace-orchestrator";
}

export function traceLabel(source = "") {
  const labels: Record<string, string> = {
    trace: "Platform",
    agent: "Agent",
    tool: "Tool",
    approval: "Approval",
    sandbox: "Sandbox",
    orchestrator: "Runtime",
    session: "Session",
  };
  return labels[source] || titleCase(String(source || "event"));
}

export function formatShortDate(timestamp?: string | null) {
  if (!timestamp) return "-";
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return "-";
  return new Intl.DateTimeFormat(undefined, {
    month: "numeric",
    day: "numeric",
    year: "numeric",
  }).format(date);
}

export function formatDurationBetween(startTimestamp?: string | null, endTimestamp?: string | null) {
  if (!startTimestamp || !endTimestamp) return "-";
  const started = new Date(startTimestamp);
  const ended = new Date(endTimestamp);
  if (Number.isNaN(started.getTime()) || Number.isNaN(ended.getTime())) return "-";
  const totalSeconds = Math.max(0, Math.round((ended.getTime() - started.getTime()) / 1000));
  const minutes = Math.floor(totalSeconds / 60);
  const seconds = totalSeconds % 60;
  return minutes ? `${minutes}m ${seconds}s` : `${seconds}s`;
}

export function formatTraceTime(timestamp?: string | null) {
  if (!timestamp) return "";
  const value = String(timestamp);
  const match = value.match(/T(\d{2}:\d{2}:\d{2})/);
  return match ? match[1] : value;
}

export function shortId(value: string) {
  if (!value) return "-";
  const text = String(value);
  return text.length > 16 ? `${text.slice(0, 12)}...` : text;
}

function titleCase(value: string) {
  return value.slice(0, 1).toUpperCase() + value.slice(1);
}
