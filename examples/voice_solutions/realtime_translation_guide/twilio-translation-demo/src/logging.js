export async function logSafely(logger, level, ...args) {
  try {
    const pending = logger?.[level]?.(...args);
    if (pending) await pending;
  } catch {
    // Logging must never interrupt cleanup or hide the error being reported.
  }
}
