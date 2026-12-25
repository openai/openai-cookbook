export function eventStatus(event: { level?: string; metadata?: { capture_status?: string } }) {
  if (event.level === "error") return "Error";
  if (event.metadata?.capture_status === "running") return "Running";
  if (event.metadata?.capture_status === "incomplete") return "Incomplete";
  return "Complete";
}

export function errorLabel(count: number) {
  return `${count} error${count === 1 ? "" : "s"}`;
}

export function runList<T extends { id: string; error_count: number }>(
  sessions: T[], selectedId: string | null, errorsOnly: boolean,
) {
  const withErrors = sessions.filter((session) => session.error_count > 0);
  const visible = errorsOnly ? withErrors : sessions;
  return {
    sessions: visible,
    selectedSession: visible.find((session) => session.id === selectedId) || visible[0] || null,
    errorRunCount: withErrors.length,
  };
}
