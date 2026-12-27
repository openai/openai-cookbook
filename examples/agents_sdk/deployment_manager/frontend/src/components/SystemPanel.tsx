import type { ContainerInfo } from "../api.ts";
import { displayDeploymentName, type AppSelection, type ManagerData } from "../deployments.ts";

export function SystemPanel({ project, deployment, containers, runtimeUrl, managerOnline }: AppSelection & {
  containers: ContainerInfo[];
  runtimeUrl?: string | null;
  managerOnline: boolean;
}) {
  const title = displayDeploymentName(deployment, project) || project?.name || "No app selected";
  return (
    <section className="app-detail system-panel primary-section">
      <div className="panel-head">
        <div>
          <p className="eyebrow">System</p>
          <h3>{title}</h3>
        </div>
      </div>
      <section className="system-section">
        <div className="diagnostics-head">
          <div>
            <p className="eyebrow">Runtime</p>
            <h3>Local app runtime</h3>
          </div>
        </div>
        <div className="app-summary">
          <div>
            <span>Status</span>
            <strong>{deployment?.status || "-"}</strong>
          </div>
          <div>
            <span>Process</span>
            <strong>{deployment?.process_pid ? `pid ${deployment.process_pid}` : "-"}</strong>
          </div>
          <div>
            <span>Target</span>
            <strong>{deployment?.target || "-"}</strong>
          </div>
          <div>
            <span>URL</span>
            <strong>{runtimeUrl || "-"}</strong>
          </div>
        </div>
      </section>
      <section className="system-section">
        <div className="diagnostics-head">
          <div>
            <p className="eyebrow">Build</p>
            <h3>Entrypoints and sandbox</h3>
          </div>
        </div>
        <div className="app-summary">
          <div>
            <span>Project</span>
            <strong>{project?.name || "-"}</strong>
          </div>
          <div>
            <span>Orchestrator</span>
            <strong>{project?.orchestrator_entrypoint || "-"}</strong>
          </div>
          <div>
            <span>Executor</span>
            <strong>{project?.executor_entrypoint || "-"}</strong>
          </div>
          <div>
            <span>Sandbox</span>
            <strong>{deployment?.sandbox_backend || "-"}</strong>
          </div>
        </div>
      </section>
      <section className="system-section">
        <div className="diagnostics-head">
          <div>
            <p className="eyebrow">Health</p>
            <h3>Reachability</h3>
          </div>
        </div>
        <div className="app-summary">
          <div>
            <span>Manager</span>
            <strong>{managerOnline ? "online" : "offline"}</strong>
          </div>
          <div>
            <span>App</span>
            <strong>{deployment?.status === "running" ? "running" : deployment?.status || "-"}</strong>
          </div>
          <div>
            <span>Containers</span>
            <strong>{containers.length}</strong>
          </div>
          <div>
            <span>Project path</span>
            <strong>{project?.path || "-"}</strong>
          </div>
        </div>
      </section>
      <section className="system-section">
        <div className="diagnostics-head">
          <div>
            <p className="eyebrow">Containers</p>
            <h3>Observed Docker containers</h3>
          </div>
          <span className="panel-count">{containers.length} total</span>
        </div>
        <ContainerList containers={containers} appName={title} />
      </section>
    </section>
  );
}

export function ManagerSystemPanel({ managerOnline, projects, deployments, sessions, containerCounts }: ManagerData & { managerOnline: boolean }) {
  const observedContainers = Object.values(containerCounts)
    .filter((count) => typeof count === "number")
    .reduce((sum, count) => sum + count, 0);
  return (
    <section className="app-detail system-panel primary-section">
      <div className="panel-head">
        <div>
          <p className="eyebrow">System</p>
          <h3>Local manager</h3>
        </div>
      </div>
      <div className="app-summary">
        <div>
          <span>Manager</span>
          <strong>{managerOnline ? "online" : "offline"}</strong>
        </div>
        <div>
          <span>Projects</span>
          <strong>{projects.length}</strong>
        </div>
        <div>
          <span>Deployments</span>
          <strong>{deployments.length}</strong>
        </div>
        <div>
          <span>Runs</span>
          <strong>{sessions.length}</strong>
        </div>
      </div>
      <section className="system-section">
        <div className="diagnostics-head">
          <div>
            <p className="eyebrow">Runtime</p>
            <h3>Local environment</h3>
          </div>
        </div>
        <div className="app-summary">
          <div>
            <span>Running apps</span>
            <strong>{deployments.filter((item) => item.status === "running").length}</strong>
          </div>
          <div>
            <span>Observed containers</span>
            <strong>{observedContainers}</strong>
          </div>
          <div>
            <span>Sandbox backends</span>
            <strong>{[...new Set(deployments.map((item) => item.sandbox_backend).filter(Boolean))].join(", ") || "-"}</strong>
          </div>
          <div>
            <span>Target</span>
            <strong>{[...new Set(deployments.map((item) => item.target).filter(Boolean))].join(", ") || "-"}</strong>
          </div>
        </div>
      </section>
      <section className="system-section">
        <div className="diagnostics-head">
          <div>
            <p className="eyebrow">Apps</p>
            <h3>Registered local apps</h3>
          </div>
        </div>
        <div className="system-app-list">
          {deployments.map((item) => (
            <div key={item.id}>
              <strong>{item.name}</strong>
              <span>{item.status} · {item.app_url || "no app url"}</span>
            </div>
          ))}
        </div>
      </section>
    </section>
  );
}

function ContainerList({ containers, appName }: { containers: ContainerInfo[]; appName: string }) {
  if (!containers.length) {
    return <div className="container-list">No Docker containers observed.</div>;
  }
  return (
    <div className="container-list">
      {containers.map((container) => (
        <div key={container.id} className="container">
          <div>
            <strong>{displayContainerName(container, appName)}</strong>
            <small>{container.role === "orchestrator" ? "app container" : container.role}</small>
          </div>
          <div>
            <code>{container.id}</code>
            <small>{container.status}</small>
          </div>
          <small>{container.image}</small>
          {formatContainerLabels(container.labels) && <small>{formatContainerLabels(container.labels)}</small>}
        </div>
      ))}
    </div>
  );
}

function formatContainerLabels(labels: ContainerInfo["labels"] = {}) {
  return ["agents-sdk.deployment-id", "agents-sdk.session-id"]
    .map((key) => labels[key] && `${key.replace("agents-sdk.", "")}=${labels[key]}`)
    .filter(Boolean)
    .join(" ");
}

function displayContainerName(container: ContainerInfo, appName: string) {
  return appName || container.name;
}
