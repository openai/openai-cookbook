import { useEffect, useRef, useState } from "react";
import { apiJson, apiText, getContainers, getDeployment } from "../api.ts";
import type { ContainerInfo, Deployment, Project, ProjectDocs } from "../api.ts";
import {
  displayDeploymentName,
  findDeploymentByAppId,
  findProjectByAppId,
  type AgentRow,
  type AppSelection,
  type Detail,
  type ManagerData,
} from "../deployments.ts";
import type { AppTab, View } from "../navigation.ts";

export function useDeployments(currentView: View, currentAppTab: AppTab) {
  const [{ project, deployment }, setSelection] = useState<AppSelection>({ project: null, deployment: null });
  const [projects, setProjects] = useState<Project[]>([]);
  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [containers, setContainers] = useState<ContainerInfo[]>([]);
  const [containerCounts, setContainerCounts] = useState<ManagerData["containerCounts"]>({});
  const [appDocs, setAppDocs] = useState<ProjectDocs | null>(null);
  const [dockerfileText, setDockerfileText] = useState("");
  const [managerOnline, setManagerOnline] = useState(false);
  const [detail, setDetail] = useState<Detail>({ title: "App logs", text: "", format: "text" });
  const deploymentIdRef = useRef<string | null>(null);

  function selectDeployment(selection: AppSelection) {
    deploymentIdRef.current = selection.deployment?.id ?? null;
    setSelection(selection);
    if (!selection.deployment) setContainers([]);
  }

  async function refreshDeployments(appId: string) {
    try {
      await apiJson("/api/health");
      setManagerOnline(true);
    } catch {
      setManagerOnline(false);
    }

    const projectPayload = await apiJson<{ projects: Project[] }>("/api/projects");
    setProjects(projectPayload.projects);

    const deploymentPayload = await apiJson<{ deployments: Deployment[] }>("/api/deployments");
    setDeployments(deploymentPayload.deployments);
    const containerCountEntries = await Promise.all(
      deploymentPayload.deployments.map(async (item): Promise<[string, number | null]> => {
        try {
          const payload = await getContainers(item.id);
          return [item.id, payload.containers.filter((container) => container.role !== "orchestrator").length];
        } catch {
          return [item.id, null];
        }
      }),
    );
    setContainerCounts(Object.fromEntries(containerCountEntries));

    const target = appId
      ? findDeploymentByAppId(deploymentPayload.deployments, appId)
      : deploymentPayload.deployments.find((item) => item.id === deploymentIdRef.current)
        || deploymentPayload.deployments.at(-1);

    if (target) return loadDeployment(target.id);

    const selection = {
      deployment: null,
      project: findProjectByAppId(projectPayload.projects, appId) || projectPayload.projects[0] || null,
    };
    selectDeployment(selection);
    return selection;
  }

  async function loadDeployment(id: string) {
    const selection = await getDeployment(id);
    selectDeployment(selection);
    const { containers } = await getContainers(id);
    setContainers(containers);
    return selection;
  }

  async function selectDeploymentRow(row: AgentRow) {
    const selection = await loadDeployment(row.id);
    setDetail({
      title: displayDeploymentName(selection.deployment, selection.project),
      text: JSON.stringify(selection, null, 2),
      format: "json",
    });
    return selection;
  }

  async function removeDeployment(id: string) {
    await apiJson(`/api/deployments/${id}`, { method: "DELETE" });
    if (deploymentIdRef.current !== id) return false;
    selectDeployment({ deployment: null, project: null });
    return true;
  }

  function showError(title: string, err: unknown) {
    setDetail({ title, text: err instanceof Error ? err.message : String(err), format: "text" });
  }

  async function loadLogs(activeDeployment = deployment, activeProject = project) {
    if (!activeDeployment) {
      setDetail({
        title: "App logs",
        text: activeProject
          ? "This app is imported but is not currently managed as a deployment, so deployment logs are unavailable."
          : "Select an app to inspect deployment logs.",
        format: "text",
      });
      return;
    }
    const logs = await apiText(`/api/deployments/${activeDeployment.id}/logs`);
    setDetail({ title: "App logs", text: logs || "No logs yet.", format: "text" });
  }

  async function loadAppDocs(activeProject = project) {
    if (!activeProject?.id) {
      setAppDocs(null);
      return;
    }
    const docs = await apiJson<ProjectDocs>(`/api/projects/${activeProject.id}/docs`);
    setAppDocs(docs);
  }

  async function loadDockerfile(activeDeployment = deployment) {
    if (!activeDeployment?.id) {
      setDockerfileText("");
      return;
    }
    try {
      const dockerfile = await apiText(`/api/deployments/${activeDeployment.id}/dockerfile`);
      setDockerfileText(dockerfile || "Dockerfile is empty.");
    } catch (err) {
      setDockerfileText(`Unable to load Dockerfile: ${err instanceof Error ? err.message : String(err)}`);
    }
  }

  useEffect(() => {
    if (currentView === "apps" && ["overview", "system"].includes(currentAppTab)) {
      loadAppDocs().catch((err) => showError("App docs error", err));
    }
  }, [currentView, currentAppTab, project?.id]);

  useEffect(() => {
    if (currentView === "apps" && currentAppTab === "overview") {
      loadDockerfile().catch(() => {});
    }
  }, [currentView, currentAppTab, deployment?.id]);

  return {
    project, projects, deployment, deployments, containers, containerCounts, managerOnline,
    appDocs, dockerfileText, detail,
    refreshDeployments, selectDeployment, selectDeploymentRow, removeDeployment,
    loadLogs, loadAppDocs, loadDockerfile, showError,
  };
}
