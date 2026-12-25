export type Logger = Partial<Pick<Console, "info" | "warn" | "error">>;

export async function logSafely(logger: Logger, level: keyof Logger, ...args: unknown[]) {
  try {
    await logger?.[level]?.(...args);
  } catch {
    // Logging must never interrupt cleanup or hide the error being reported.
  }
}
