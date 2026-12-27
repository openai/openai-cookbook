import { useEffect, useState } from "react";
import { apiText } from "../api.ts";
import { displayDeploymentName, type AgentRow, type AppSelection } from "../deployments.ts";

export function AppLogsPanel({ deployment, project, appRows, onSelectApp }: AppSelection & {
  appRows: AgentRow[];
  onSelectApp?: (rowId: string) => void;
}) {
  const title = displayDeploymentName(deployment, project);
  const [refresh, setRefresh] = useState(0);
  const [logs, setLogs] = useState<string | null>(null);
  const [error, setError] = useState("");
  const id = deployment?.id;

  useEffect(() => {
    if (!id) return;
    let active = true;
    setLogs(null);
    setError("");
    apiText(`/api/deployments/${id}/logs`)
      .then((text) => {
        if (active) setLogs(text || "No logs yet.");
      })
      .catch((err: Error) => {
        if (active) setError(`Unable to load logs. ${err.message}`);
      });
    return () => { active = false; };
  }, [id, refresh]);

  return (
    <section className="pane app-logs-panel primary-section">
      <div className="panel-head">
        <div>
          <p className="eyebrow">Logs</p>
          {onSelectApp && appRows.length > 0 ? (
            <select
              className="app-title-select"
              aria-label="App logs"
              value={id ?? ""}
              onChange={(event) => onSelectApp(event.target.value)}
            >
              {!id && <option value="" disabled>Choose an app</option>}
              {appRows.map((row) => (
                <option key={row.id} value={row.id}>
                  {row.name} logs
                </option>
              ))}
            </select>
          ) : (
            <h3>{title ? `${title} logs` : "No app selected"}</h3>
          )}
        </div>
        <div className="logs-actions">
          <button type="button" className="ghost" onClick={() => setRefresh(refresh + 1)} disabled={!id || (!logs && !error)}>
            Refresh logs
          </button>
        </div>
      </div>
      <pre className="logs" role={error ? "alert" : undefined}>
        {!id ? "Select an app to inspect deployment logs." : error || logs || "Loading logs…"}
      </pre>
    </section>
  );
}
