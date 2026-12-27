import type { SessionInfo, TimelineEvent } from "./api.ts";
import { runId } from "./runList.ts";
import { findTraceId } from "./trace.ts";

export function exportRunTraceJson(selectedSession: SessionInfo | null, events: TimelineEvent[]) {
  if (!selectedSession) return;
  const traceId = findTraceId(selectedSession, events);
  const traceEvents = traceEventsForExport(selectedSession, events);
  const spans = traceEvents
    .map((event) => traceEventToSpan(event, traceId))
    .sort(compareTraceSpans);
  const payload = {
    object: "run_trace_export",
    exported_at: new Date().toISOString(),
    trace_id: traceId || null,
    run: {
      id: selectedSession.id,
      run_id: runId(selectedSession),
      deployment_id: selectedSession.deployment_id,
      deployment_name: selectedSession.deployment_name,
      project_id: selectedSession.project_id,
      project_name: selectedSession.project_name,
      status: selectedSession.status,
      started_at: selectedSession.started_at,
      updated_at: selectedSession.updated_at,
      trace_id: selectedSession.trace_id || traceId || null,
      trace_url: selectedSession.trace_url || null,
    },
    span_count: spans.length,
    spans,
  };
  const appName = selectedSession.deployment_name || selectedSession.project_name || "run";
  downloadJsonFile(`${safeFilenamePart(appName)}-${safeFilenamePart(runId(selectedSession))}-trace.json`, payload);
}

function downloadJsonFile(fileName: string, payload: unknown) {
  const blob = new Blob([`${JSON.stringify(payload, null, 2)}\n`], { type: "application/json" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = fileName;
  document.body.appendChild(link);
  link.click();
  link.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
}

export function traceEventsForExport(selectedSession: SessionInfo, events: TimelineEvent[]) {
  const traceId = findTraceId(selectedSession, events);
  return events.filter((event) => {
    const eventTraceId = event.trace_id || event.traceId || event.metadata?.trace_id || event.metadata?.traceId;
    const spanId = event.span_id || event.spanId || event.metadata?.span_id || event.metadata?.spanId || event.id;
    if (traceId) return eventTraceId === traceId;
    return Boolean(eventTraceId || String(spanId || "").startsWith("span_"));
  });
}

function traceEventToSpan(event: TimelineEvent, traceId: string) {
  const metadata = event.metadata || {};
  return {
    id: metadata.span_id || event.span_id || event.id || null,
    trace_id: metadata.trace_id || event.trace_id || traceId || null,
    parent_id: metadata.parent_id || event.parent_id || null,
    started_at: metadata.started_at || event.timestamp || null,
    ended_at: metadata.ended_at || null,
    duration_ms: metadata.duration_ms ?? null,
    span_data: metadata.span_data || null,
    source: event.source || null,
    type: event.type || null,
    message: event.message || null,
    level: event.level || null,
  };
}

type TraceSpan = ReturnType<typeof traceEventToSpan>;

function compareTraceSpans(left: TraceSpan, right: TraceSpan) {
  const leftTime = Date.parse(left.started_at || "");
  const rightTime = Date.parse(right.started_at || "");
  if (!Number.isNaN(leftTime) && !Number.isNaN(rightTime) && leftTime !== rightTime) {
    return leftTime - rightTime;
  }
  return String(left.id || "").localeCompare(String(right.id || ""));
}

function safeFilenamePart(value: string) {
  return String(value || "trace")
    .trim()
    .replace(/[^a-z0-9._-]+/gi, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 80) || "trace";
}
