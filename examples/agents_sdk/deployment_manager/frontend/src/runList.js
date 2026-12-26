export function eventStatus(event) {
  if (event.level === "error") return "Error";
  if (event.metadata?.capture_status === "running") return "Running";
  if (event.metadata?.capture_status === "incomplete") return "Incomplete";
  return "Complete";
}

export function errorLabel(count) {
  return `${count} error${count === 1 ? "" : "s"}`;
}

export function sessionTraceId(session) {
  return session?.trace_id || session?.traceId || session?.metadata?.trace_id || session?.metadata?.traceId || "";
}

// A run follows new turns. An event link pins the turn containing that event.
export function sessionUrlPatch(session, eventId = null) {
  const traceId = eventId && sessionTraceId(session);
  return { traceId: traceId || null, sessionId: traceId ? null : session?.id || null, eventId };
}

export function findSessionByUrlState(sessions, { traceId, sessionId }) {
  if (!traceId && !sessionId) return null;
  let matches = traceId
    ? sessions.filter((session) => sessionTraceId(session) === traceId)
    : sessions.filter((session) => session.id === sessionId);
  // Older links sometimes use a bare run key. Never guess between deployments.
  if (!traceId && !matches.length && !sessionId.includes(":")) {
    matches = sessions.filter((session) => session.expense_id === sessionId);
  }
  return matches.length === 1 ? matches[0] : null;
}

export function runList(sessions, selectedId, errorsOnly, link = null) {
  const withErrors = sessions.filter((session) => session.error_count > 0);
  const visible = errorsOnly ? withErrors : sessions;
  const hasLink = Boolean(link?.traceId || link?.sessionId);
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
