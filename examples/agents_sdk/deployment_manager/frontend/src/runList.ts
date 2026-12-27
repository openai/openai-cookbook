import type { SessionInfo, TimelineEvent } from "./api.ts";

export interface RunLink {
  sessionId?: string | null;
  traceId?: string | null;
  eventId?: string | null;
}

type SessionRef = Pick<SessionInfo, "id" | "trace_id" | "traceId" | "metadata">
  & Partial<Pick<SessionInfo, "expense_id">>;

export function eventStatus(event: Partial<Pick<TimelineEvent, "level" | "metadata">>) {
  if (event.level === "error") return "Error";
  if (event.metadata?.capture_status === "running") return "Running";
  if (event.metadata?.capture_status === "incomplete") return "Incomplete";
  return "Complete";
}

export function errorLabel(count: number) {
  return `${count} error${count === 1 ? "" : "s"}`;
}

export function sessionTraceId(session: SessionRef | null) {
  return session?.trace_id || session?.traceId || session?.metadata?.trace_id || session?.metadata?.traceId || "";
}

// A run follows new turns. An event link pins the turn containing that event.
export function sessionUrlPatch(session: SessionRef | null, eventId: string | null = null) {
  const traceId = eventId && sessionTraceId(session);
  return { traceId: traceId || null, sessionId: traceId ? null : session?.id || null, eventId };
}

export function findSessionByUrlState<T extends SessionRef>(
  sessions: T[],
  { traceId, sessionId }: RunLink,
) {
  if (!traceId && !sessionId) return null;
  let matches = traceId
    ? sessions.filter((session) => sessionTraceId(session) === traceId)
    : sessions.filter((session) => session.id === sessionId);
  // Older links sometimes use a bare run key. Never guess between deployments.
  if (!traceId && !matches.length && sessionId && !sessionId.includes(":")) {
    matches = sessions.filter((session) => session.expense_id === sessionId);
  }
  return matches.length === 1 ? matches[0] : null;
}

export function runList<T extends SessionRef & Pick<SessionInfo, "error_count">>(
  sessions: T[],
  selectedId: string | null,
  errorsOnly: boolean,
  link: RunLink | null = null,
) {
  const withErrors = sessions.filter((session) => session.error_count > 0);
  const visible = errorsOnly ? withErrors : sessions;
  const hasLink = link?.traceId || link?.sessionId;
  const selected = hasLink
    ? findSessionByUrlState(visible, link)
    : visible.find((session) => session.id === selectedId);
  // The error filter intentionally advances to the next matching run.
  const fallback = errorsOnly || !hasLink ? visible[0] : null;
  return {
    sessions: visible,
    selectedSession: selected || fallback || null,
    errorRunCount: withErrors.length,
  };
}

export function runId(session: SessionInfo) {
  return session?.expense_id || session?.id || "-";
}
