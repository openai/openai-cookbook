// Fields consumed by the UI from the manager's local Flask API (app/models.py).
export interface Project {
  id: string;
  name: string;
  path: string;
  app_url: string | null;
  orchestrator_entrypoint: string | null;
  executor_entrypoint: string | null;
}

export interface ProjectDocs {
  agent_interactions_url: string | null;
  agent_sequence_url: string | null;
  prompt: string;
  prompt_path: string | null;
}

export interface Deployment {
  id: string;
  project_id: string;
  name: string;
  target: "local-process" | "local-docker";
  status: "draft" | "starting" | "running" | "stopped" | "failed";
  sandbox_backend: string;
  port: number;
  app_url: string | null;
  process_pid: number | null;
  dockerfile_path: string | null;
}

export interface ContainerInfo {
  id: string;
  name: string;
  role: string;
  image: string;
  status: string;
  labels: Record<string, string>;
}

// Older captures also use camelCase identifiers or put them in metadata.
interface TraceIds {
  trace_id?: string | null;
  traceId?: string;
}

export interface SessionInfo extends TraceIds {
  id: string;
  deployment_id: string;
  deployment_name: string | null;
  project_id: string;
  project_name: string | null;
  expense_id: string;
  status: string;
  event_count: number;
  error_count: number;
  trace_url: string | null;
  started_at: string | null;
  updated_at: string | null;
  metadata?: TraceIds;
}

interface SpanFields extends TraceIds {
  span_id?: string;
  spanId?: string;
  parent_id?: string | null;
  parentId?: string;
  duration_ms?: number;
  durationMs?: number;
}

export interface TimelineEvent extends SpanFields {
  id: string;
  timestamp: string;
  source: string;
  type: string;
  level: string;
  message: string;
  summary?: string;
  error?: string;
  metadata: SpanFields & {
    capture_status?: string;
    started_at?: string;
    ended_at?: string;
    span_data?: {
      type?: string;
      name?: string;
      to_agent?: string;
      data?: { sdk_span_type?: string };
    };
  };
}

async function request(path: string, options: RequestInit = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (!response.ok) {
    const type = response.headers.get("content-type") || "";
    if (type.includes("application/json")) {
      const body: unknown = await response.json().catch(() => null);
      if (body && typeof body === "object" && "detail" in body && typeof body.detail === "string") {
        throw new Error(body.detail);
      }
    } else if (!type.includes("text/html")) {
      const message = await response.text();
      if (message) throw new Error(message);
    }
    throw new Error(`HTTP ${response.status}`);
  }
  return response;
}

export async function apiJson<T = unknown>(path: string, options?: RequestInit): Promise<T> {
  const response = await request(path, options);
  return response.json();
}

export async function apiText(path: string) {
  const response = await request(path);
  return response.text();
}

export function getContainers(id: string) {
  return apiJson<{ containers: ContainerInfo[] }>(`/api/deployments/${id}/containers`);
}
