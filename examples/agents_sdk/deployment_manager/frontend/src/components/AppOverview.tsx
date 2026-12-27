import { useEffect, useState } from "react";
import { apiJson, apiText, type ProjectDocs, type SessionInfo } from "../api.ts";
import { displayDeploymentName, type AppSelection } from "../deployments.ts";
import { runId } from "../runList.ts";
import { MarkdownView } from "./MarkdownView.tsx";

export function AppOverviewPanel({ project, deployment, sessions, onOpenRun }: AppSelection & {
  sessions: SessionInfo[];
  onOpenRun: (session: SessionInfo) => void;
}) {
  const [docs, setDocs] = useState<ProjectDocs | null>(null);
  const [docsError, setDocsError] = useState("");
  const [dockerfile, setDockerfile] = useState("Loading Dockerfile…");
  const projectId = project?.id;
  const deploymentId = deployment?.id;

  useEffect(() => {
    if (!projectId) return;
    let active = true;
    apiJson<ProjectDocs>(`/api/projects/${projectId}/docs`).then((data) => {
      if (active) setDocs(data);
    }).catch((err: Error) => {
      if (active) setDocsError(`Unable to load project docs. ${err.message}`);
    });
    return () => { active = false; };
  }, [projectId]);

  useEffect(() => {
    if (!deploymentId) return;
    let active = true;
    apiText(`/api/deployments/${deploymentId}/dockerfile`).then((text) => {
      if (active) setDockerfile(text || "Dockerfile is empty.");
    }).catch((err: Error) => {
      if (active) setDockerfile(`Unable to load Dockerfile: ${err.message}`);
    });
    return () => { active = false; };
  }, [deploymentId]);

  const title = displayDeploymentName(deployment, project) || project?.name || "No app selected";
  const latestRun = sessions[0] || null;
  return (
    <section className="app-detail app-overview primary-section">
      <div className="panel-head">
        <div>
          <p className="eyebrow">Overview</p>
          <h3>{title}</h3>
        </div>
      </div>
      <div className="app-summary">
        <div>
          <span>Status</span>
          <strong>{deployment?.status || "not deployed"}</strong>
        </div>
        <div>
          <span>Latest run</span>
          <strong>{latestRun ? `Run ID ${runId(latestRun)}` : "No runs"}</strong>
        </div>
        <div>
          <span>Runtime</span>
          <strong>{deployment ? `${deployment.target} · ${deployment.sandbox_backend}` : "-"}</strong>
        </div>
      </div>
      {latestRun && (
        <section className="overview-callout">
          <div>
            <p className="eyebrow">Latest run</p>
            <h3>{latestRun.status} · {latestRun.event_count} events</h3>
          </div>
          <button type="button" className="ghost" onClick={() => onOpenRun(latestRun)}>
            Open run
          </button>
        </section>
      )}
      <div className="app-doc-images">
        <DocImage title="Agent interactions" src={docs?.agent_interactions_url} />
        <DocImage title="Agent sequence" src={docs?.agent_sequence_url} />
      </div>
      <section className="prompt-doc">
        <div className="prompt-head">
          <p className="eyebrow">Prompt</p>
          <h3>{docs?.prompt_path || "docs/prompt.md"}</h3>
        </div>
        {docsError ? (
          <p role="alert">{docsError}</p>
        ) : (
          <MarkdownView className="markdown-body prompt-content" text={docs?.prompt || "No docs/prompt.md found for this app."} />
        )}
      </section>
      <section className="prompt-doc dockerfile-doc">
        <div className="prompt-head">
          <p className="eyebrow">Dockerfile</p>
          <h3>{deployment?.dockerfile_path || "Dockerfile"}</h3>
        </div>
        <pre className="logs dockerfile-content">{dockerfile || "No Dockerfile loaded for this app."}</pre>
      </section>
    </section>
  );
}

function DocImage({ title, src }: { title: string; src?: string | null }) {
  return (
    <figure className="doc-image">
      <figcaption>{title}</figcaption>
      {src ? (
        <a href={src} target="_blank" rel="noreferrer" title={`Open ${title}`}>
          <img src={src} alt={title} />
        </a>
      ) : (
        <div>No image found</div>
      )}
    </figure>
  );
}
