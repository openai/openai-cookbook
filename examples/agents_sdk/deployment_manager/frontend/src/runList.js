export function errorLabel(count) {
  return `${count} error${count === 1 ? "" : "s"}`;
}

export function runList(sessions, selectedId, errorsOnly) {
  const withErrors = sessions.filter((session) => session.error_count > 0);
  const visible = errorsOnly ? withErrors : sessions;
  return {
    sessions: visible,
    selectedSession: visible.find((session) => session.id === selectedId) || visible[0] || null,
    errorRunCount: withErrors.length,
  };
}
