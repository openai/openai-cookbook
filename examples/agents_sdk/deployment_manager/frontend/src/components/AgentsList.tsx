import type { MouseEvent } from "react";
import { AppWindow, Boxes, FileText, ListTree, Trash2 } from "lucide-react";
import type { Deployment, Project } from "../api.ts";
import type { AgentRow } from "../deployments.ts";
import type { AppDetailTab, AppTab } from "../navigation.ts";

export function AgentsList({
  rows,
  selectedDeployment,
  activeTab,
  onOpen,
  onRemoveDeployment,
}: {
  rows: AgentRow[];
  selectedDeployment: Deployment | null;
  activeTab: AppTab;
  onOpen: (row: AgentRow, tab: AppDetailTab) => void;
  onRemoveDeployment: (row: AgentRow) => void;
}) {
  return (
    <section className="agents-panel primary-section">
      <div className="panel-head agents-panel-head">
        <span className="panel-count">{rows.length} total</span>
      </div>
      <div className={`agent-list ${rows.length ? "" : "empty"}`} role="table" aria-label="Local apps">
        {rows.length ? (
          <>
            <div className="agent-table-head" role="row">
              <span aria-hidden="true" />
              <span role="columnheader">App</span>
              <span role="columnheader">URL</span>
              <span role="columnheader">Status</span>
              <span role="columnheader">Actions</span>
            </div>
            {rows.map((row) => {
              const appUrl = row.appUrl;
              const rowIsSelected = row.id === selectedDeployment?.id;
              return (
                <div
                  key={row.id}
                  role="row"
                  tabIndex={0}
                  aria-selected={rowIsSelected}
                  className={`agent-row ${rowIsSelected ? "active" : ""}`}
                  onClick={() => onOpen(row, "overview")}
                  onKeyDown={(event) => {
                    if (event.currentTarget !== event.target) return;
                    if (event.key === "Enter" || event.key === " ") {
                      event.preventDefault();
                      onOpen(row, "overview");
                    }
                  }}
                >
                  <span className={`agent-status ${row.status}`} aria-hidden="true" />
                  <span className="agent-main" role="cell">
                    <strong>{row.name}</strong>
                    <em>{projectFolderName(row.project)}</em>
                    <small>
                      {row.orchestrator || "main.py"} · {row.executor || "executor not detected"}
                    </small>
                  </span>
                  <span className="agent-url-cell" role="cell">
                    {appUrl ? (
                      <span className="agent-url-row">
                        <a
                          className="agent-url"
                          href={appUrl}
                          target="_blank"
                          rel="noreferrer"
                          onClick={(event) => event.stopPropagation()}
                        >
                          {appUrl}
                        </a>
                        <button type="button" className="ghost agent-open-app" onClick={(event) => navigateToRuntime(event, appUrl)}>
                          <AppWindow aria-hidden="true" size={15} strokeWidth={1.8} />
                          Open app
                        </button>
                      </span>
                    ) : (
                      <span className="agent-url-row">
                        <span className="muted">-</span>
                        <span className="ghost disabled agent-open-app">
                          <AppWindow aria-hidden="true" size={15} strokeWidth={1.8} />
                          Open app
                        </span>
                      </span>
                    )}
                  </span>
                  <span role="cell">
                    <span className={`status-badge ${row.status}`}>{row.status}</span>
                  </span>
                  <span className="agent-actions" role="cell" onClick={(event) => event.stopPropagation()}>
                    <button
                      type="button"
                      className={`ghost ${rowIsSelected && activeTab === "runs" ? "active" : ""}`}
                      aria-pressed={rowIsSelected && activeTab === "runs"}
                      onClick={() => onOpen(row, "runs")}
                    >
                      <ListTree aria-hidden="true" size={15} strokeWidth={1.8} />
                      Traces
                    </button>
                    <button
                      type="button"
                      className={`ghost ${rowIsSelected && activeTab === "logs" ? "active" : ""}`}
                      aria-pressed={rowIsSelected && activeTab === "logs"}
                      onClick={() => onOpen(row, "logs")}
                    >
                      <FileText aria-hidden="true" size={15} strokeWidth={1.8} />
                      Logs
                    </button>
                    <button
                      type="button"
                      className={`ghost ${rowIsSelected && activeTab === "system" ? "active" : ""}`}
                      aria-pressed={rowIsSelected && activeTab === "system"}
                      onClick={() => onOpen(row, "system")}
                    >
                      <Boxes aria-hidden="true" size={15} strokeWidth={1.8} />
                      System
                    </button>
                    {row.deployment && (
                      <button type="button" className="ghost danger" onClick={() => onRemoveDeployment(row)}>
                        <Trash2 aria-hidden="true" size={15} strokeWidth={1.8} />
                        Remove
                      </button>
                    )}
                  </span>
                </div>
              );
            })}
          </>
        ) : (
          <div className="agent-empty">
            <strong>No apps deployed</strong>
            <span>See the README for the <code>make deploy</code> command.</span>
            <span>Deployed apps will appear here with traces, logs, and runtime state.</span>
          </div>
        )}
      </div>
    </section>
  );
}

function navigateToRuntime(event: MouseEvent, url: string) {
  event.preventDefault();
  event.stopPropagation();
  window.location.assign(url);
}

function projectFolderName(project: Project | null) {
  const value = project?.path || project?.id;
  if (!value) return "No project folder";
  const normalized = String(value).replace(/\/+$/, "");
  return normalized.split("/").pop() || normalized;
}
