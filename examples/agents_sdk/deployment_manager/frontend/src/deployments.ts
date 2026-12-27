import type { Deployment, Project, SessionInfo } from "./api.ts";

export interface AppSelection {
  deployment: Deployment | null;
  project: Project | null;
}

export interface ManagerData {
  projects: Project[];
  deployments: Deployment[];
  sessions: SessionInfo[];
  containerCounts: Record<string, number | null>;
}

export type AgentRow = ReturnType<typeof buildAgentRows>[number];
export type Detail = { title: string; text: string; format: "text" | "json" | "markdown" };

export function findDeploymentByAppId(deployments: Deployment[], appId: string) {
  if (!appId) return null;
  return deployments.find((item) => [item.id, item.name, item.project_id].filter(Boolean).includes(appId)) || null;
}

export function findProjectByAppId(projects: Project[], appId: string) {
  if (!appId) return null;
  return projects.find((item) => [item.id, item.name].filter(Boolean).includes(appId)) || null;
}

export function buildAgentRows({ projects, deployments, sessions }: Pick<ManagerData, "projects" | "deployments" | "sessions">) {
  const projectsById = new Map(projects.map((item) => [item.id, item]));
  return deployments.map((deployment) => {
    const project = projectsById.get(deployment.project_id) || null;
    return {
      id: deployment.id,
      name: displayDeploymentName(deployment, project) || deployment.id,
      deployment,
      project,
      status: deployment.status || "unknown",
      appUrl: deployment.app_url || project?.app_url,
      latestSession: sessions.find((session) => session.deployment_id === deployment.id) || null,
      orchestrator: project?.orchestrator_entrypoint,
      executor: project?.executor_entrypoint,
    };
  });
}

export function selectedAppRowId(rows: AgentRow[], deployment: Deployment | null, project: Project | null) {
  const row = rows.find((item) => {
    if (deployment?.id && item.deployment?.id === deployment.id) return true;
    return project?.id && item.project?.id === project.id;
  });
  return row?.id || rows[0]?.id || "";
}

export function displayDeploymentName(deployment: Deployment | null, project: Project | null) {
  if (!deployment) return project?.name || "";
  if (project?.name && deployment.name === `${project.name} local`) {
    return project.name;
  }
  return deployment.name || project?.name || deployment.id;
}
