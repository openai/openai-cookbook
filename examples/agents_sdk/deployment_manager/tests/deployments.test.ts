import assert from "node:assert/strict";
import test from "node:test";
import type { Deployment, SessionInfo } from "../frontend/src/api.ts";
import { buildAgentRows, findDeploymentByAppId } from "../frontend/src/deployments.ts";
import { buildTraceTimeline } from "../frontend/src/runActivity.ts";

const alpha: Deployment = {
  id: "alpha",
  name: "Demo",
  project_id: "shared",
  target: "local-process",
  status: "stopped",
  sandbox_backend: "docker",
  port: 8421,
  app_url: null,
  process_pid: null,
  dockerfile_path: null,
};
const beta = { ...alpha, id: "beta", port: 8422 };

test("deployment IDs take priority and ambiguous app links stay unselected", () => {
  assert.equal(findDeploymentByAppId([{ ...alpha, name: "beta" }, beta], "beta"), beta);
  assert.equal(findDeploymentByAppId([alpha, beta], "Demo"), null);
  assert.equal(findDeploymentByAppId([alpha, beta], "shared"), null);
  assert.equal(findDeploymentByAppId([alpha, beta], "missing"), null);
  assert.equal(findDeploymentByAppId([alpha], "shared"), alpha);
  assert.equal(findDeploymentByAppId([alpha], "Demo"), alpha);
});

test("activity and latest runs stay with the right deployment of a shared project", () => {
  const first: SessionInfo = {
    id: "alpha:chat",
    expense_id: "chat",
    project_id: alpha.project_id,
    project_name: "Example",
    deployment_id: alpha.id,
    deployment_name: alpha.name,
    status: "completed",
    event_count: 1,
    error_count: 0,
    started_at: "2026-01-01T10:00:00Z",
    updated_at: null,
    trace_id: null,
    trace_url: null,
  };
  const second = { ...first, id: "beta:chat", deployment_id: beta.id };
  const sessions = [second, first];
  const rows = buildAgentRows({ projects: [], deployments: [alpha, beta], sessions });
  const { lanes } = buildTraceTimeline(sessions, "all", rows);
  assert.deepEqual(rows.map((row) => row.latestSession), [first, second]);
  assert.deepEqual(lanes.map((lane) => lane.runs.map((run) => run.session)), [[first], [second]]);
});
