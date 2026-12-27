export type Role = "caller" | "assistant";
export type Interval = { startMs: number; endMs: number };
export type Speech = Interval & { text: string; action?: string };
export type Turn = Speech & { role: Role; responseLatencyMs?: number };

interface Interaction {
  type: string;
  caller_end_ms?: number | null;
  assistant_start_ms?: number | null;
  latency_ms?: number | null;
}

export type ResponseEvent = Interaction & { caller_end_ms: number; assistant_start_ms: number };
export type Marker = { timeMs: number; label: string; lane?: number } & (
  | { kind: "tool"; toolIndex: number; status: string }
  | { kind: "delegation"; delegationIndex: number }
);

interface ToolCall {
  name: string;
  status: string;
  timeMs: number | null;
  arguments: unknown;
  delegationIndex?: number;
}

interface Delegation {
  target: string;
  status: string;
  timeMs: number | null;
  responseCount: number | null;
  responses: string[];
  toolCount: number | null;
  tools: { name: string; status: string; toolIndex?: number }[];
}

export type Activity = ({ kind: "tool" } & ToolCall) | ({ kind: "delegation" } & Delegation);

export interface Scenario {
  id: string;
  title: string;
  status: string;
  timelineProvenance: string;
  audioData: string;
  waveform: { durationMs: number; caller: number[]; assistant: number[] };
  tracks: Record<Role, Speech[]>;
  overlaps: Interval[];
  turns: Turn[];
  delegations?: Delegation[];
  toolCalls?: ToolCall[];
  eventAnnotations: Marker[];
  interactionEvents: Interaction[];
  interactionCounts: Record<string, number>;
  finalMetrics: Record<string, unknown> & { audio?: Record<string, unknown> };
  metrics: unknown;
  task: unknown;
  tools: { expected_count?: number; matched_count?: number };
  completion: { rationale?: string };
}

// The Python exporter supplies this projection of the saved RUN artifacts.
export interface ViewerData {
  run: { audioProvenance: string; configuration: { tick_ms?: number } };
  scenarios: Scenario[];
}
