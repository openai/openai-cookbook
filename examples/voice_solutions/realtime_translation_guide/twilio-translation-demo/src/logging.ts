type LogArgs = [message: string, ...details: unknown[]];
export type Logger = Partial<Record<"info" | "warn" | "error", (...args: LogArgs) => unknown>>;

export async function logSafely(logger: Logger, level: keyof Logger, ...args: LogArgs) {
  try {
    const pending = logger?.[level]?.(...args);
    if (pending) await pending;
  } catch {
    // Logging must never interrupt cleanup or hide the error being reported.
  }
}
