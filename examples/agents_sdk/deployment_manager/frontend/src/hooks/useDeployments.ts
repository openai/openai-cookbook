import { useState } from "react";
import { apiJson, getContainers } from "../api.ts";
import type { ContainerInfo, Deployment, Project } from "../api.ts";
import { findDeploymentByAppId } from "../deployments.ts";

export function useDeployments(appId: string) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [containersById, setContainersById] = useState<Record<string, ContainerInfo[] | null>>({});
  const [managerOnline, setManagerOnline] = useState(false);
  const deployment = findDeploymentByAppId(deployments, appId);
  const project = projects.find((item) => item.id === deployment?.project_id) ?? null;
  const containerCounts = Object.fromEntries(
    Object.entries(containersById).map(([id, items]) => [
      id, items?.filter((container) => container.role !== "orchestrator").length ?? null,
    ]),
  );

  async function refreshDeployments() {
    try {
      await apiJson("/api/health");
      setManagerOnline(true);
    } catch {
      setManagerOnline(false);
    }
    const [projectPayload, deploymentPayload] = await Promise.all([
      apiJson<{ projects: Project[] }>("/api/projects"),
      apiJson<{ deployments: Deployment[] }>("/api/deployments"),
    ]);
    setProjects(projectPayload.projects);
    setDeployments(deploymentPayload.deployments);
    const entries = await Promise.all(
      deploymentPayload.deployments.map(async ({ id }) => {
        const result = await getContainers(id).catch(() => null);
        return [id, result?.containers ?? null] as const;
      }),
    );
    setContainersById(Object.fromEntries(entries));
    return deploymentPayload.deployments;
  }

  return {
    project, projects, deployment, deployments, containerCounts, managerOnline,
    containers: deployment ? containersById[deployment.id] ?? [] : [],
    refreshDeployments,
  };
}
