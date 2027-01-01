import type { AgentSessionEvent } from "openai/resources/beta/agents/agents";

// Remove terminal controls before matching. Removing them afterwards can
// reassemble a key that was split by a control character.
function plainText(text: string) {
  return text.replace(/[\x00-\x08\x0b-\x1f\x7f-\x9f\p{Cf}]/gu, "");
}

export function redact(text: string, secrets: readonly string[]) {
  let clean = plainText(text);
  for (const secret of [...secrets].sort((a, b) => b.length - a.length)) {
    if (secret) clean = clean.replaceAll(secret, "[redacted]");
  }
  return clean.replace(/sk-[A-Za-z0-9_-]{12,}/gu, "[redacted]");
}

export class TextOutput {
  // Adjacent output parts share a terminal. A part boundary is not a safe
  // place to emit a partial key or connection URL.
  readonly #streamed = new Set<string>();
  #pending = "";
  #omitting = false;

  constructor(
    private readonly safe: (text: string) => string,
    private readonly write: (text: string) => void,
  ) {}

  delta(part: string, text: string) {
    if (!text) return;
    this.#streamed.add(part);
    this.#append(text);
  }

  done(part: string, fallback: string) {
    if (!this.#streamed.delete(part)) this.#append(fallback);
  }

  #append(text: string) {
    // Scan only new characters. Bound memory even for unbroken binary data.
    let ready = "";
    for (const [chunk] of plainText(text).matchAll(/\s+|\S+/gu)) {
      if (/^\s/u.test(chunk)) {
        ready += this.#pending + chunk;
        this.#pending = "";
        this.#omitting = false;
      } else if (!this.#omitting) {
        this.#pending += chunk;
        if (this.#pending.length > 8192) {
          this.#pending = "[long token omitted]";
          this.#omitting = true;
        }
      }
    }
    if (ready) this.write(this.safe(ready));
  }

  // A command is displayed on its own line. Finish the preceding word first,
  // but keep track of streamed parts until their done events arrive.
  endLine() {
    if (this.#pending) this.write(this.safe(this.#pending));
    this.#pending = "";
    this.#omitting = false;
  }

  flush() {
    this.endLine();
    this.#streamed.clear();
  }
}

export type TurnOutcome = "completed" | "cancelled" | "failed";
export type EventUpdate =
  | { kind: "connected" | "disconnected" | "idle" }
  | { kind: "turn-started"; turnId: string }
  | { kind: "fatal"; message: string }
  | { kind: "turn"; turnId: string; outcome: TurnOutcome }
  | { kind: "text"; phase: "delta" | "done"; part: string; text: string }
  | { kind: "command"; command: string; phase: "started" | "finished"; exitCode: number | null };

export function reduceEvent(event: AgentSessionEvent): EventUpdate | undefined {
  switch (event.type) {
    case "agent.session.environment.connected":
      return { kind: "connected" };
    case "agent.session.environment.disconnected":
      return { kind: "disconnected" };
    case "agent.session.environment.failed":
      return { kind: "fatal", message: "Executor registration failed." };
    case "agent.session.environment.expired":
      return { kind: "fatal", message: "The executor environment expired." };
    case "agent.session.failed":
      return { kind: "fatal", message: "The Agents API marked the session failed." };
    case "error":
      return { kind: "fatal", message: "The Agents API stream reported an error." };
    case "agent.session.idle":
      return { kind: "idle" };
    case "agent.session.turn.created":
      if (event.turn.subagent_id == null) return { kind: "turn-started", turnId: event.turn_id };
      return;
    case "agent.session.turn.completed":
    case "agent.session.turn.cancelled":
    case "agent.session.turn.failed":
      if (event.turn.subagent_id != null) return;
      return {
        kind: "turn",
        turnId: event.turn_id,
        outcome: event.type === "agent.session.turn.completed" ? "completed"
          : event.type === "agent.session.turn.cancelled" ? "cancelled" : "failed",
      };
    case "agent.session.turn.output_text.delta":
    case "agent.session.turn.output_text.done":
      return {
        kind: "text",
        part: `${event.item_id}:${event.content_index}`,
        phase: event.type === "agent.session.turn.output_text.delta" ? "delta" : "done",
        text: event.type === "agent.session.turn.output_text.delta" ? event.delta : event.text,
      };
    case "agent.session.turn.item.added":
    case "agent.session.turn.item.done":
      if (event.item.type !== "command_execution") return;
      return {
        kind: "command",
        command: event.item.command,
        phase: event.type === "agent.session.turn.item.added" ? "started" : "finished",
        exitCode: event.item.exit_code,
      };
  }
}
