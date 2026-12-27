import { displayDeploymentName, type AgentRow, type AppSelection, type Detail } from "../deployments.ts";
import { DetailContent } from "./EventDetails.tsx";

export function AppLogsPanel({ detail, deployment, project, appRows = [], selectedAppId = "", onSelectApp, onRefresh }: AppSelection & {
  detail: Detail;
  appRows?: AgentRow[];
  selectedAppId?: string;
  onSelectApp?: (rowId: string) => void;
  onRefresh: () => void;
}) {
  const logDetail: Detail = detail.title === "App logs" ? detail : { title: "App logs", text: "No logs loaded yet.", format: "text" };
  const title = displayDeploymentName(deployment, project) || project?.name;
  const canSelectApp = onSelectApp && appRows.length > 0;
  return (
    <section className="pane app-logs-panel primary-section">
      <div className="panel-head">
        <div>
          <p className="eyebrow">Logs</p>
          {canSelectApp ? (
            <select
              className="app-title-select"
              aria-label="App logs"
              value={selectedAppId}
              onChange={(event) => onSelectApp(event.target.value)}
            >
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
          <button type="button" className="ghost" onClick={onRefresh} disabled={!deployment}>
            Refresh logs
          </button>
        </div>
      </div>
      <DetailContent detail={logDetail} />
    </section>
  );
}
