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

export function findDeploymentByAppId(deployments: Deployment[], appId: string) {
  if (!appId) return deployments.at(-1) ?? null;
  const exact = deployments.find((deployment) => deployment.id === appId);
  if (exact) return exact;
  // Older links may use a name or project ID. Never guess between deployments.
  const matches = deployments.filter((item) => item.name === appId || item.project_id === appId);
  return matches.length === 1 ? matches[0] : null;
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

export function displayDeploymentName(deployment: Deployment | null, project: Project | null) {
  if (!deployment) return project?.name || "";
  if (project?.name && deployment.name === `${project.name} local`) {
    return project.name;
  }
  return deployment.name || project?.name || deployment.id;
}
