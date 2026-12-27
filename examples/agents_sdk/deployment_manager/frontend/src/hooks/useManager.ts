import { useEffect, useEffectEvent, useMemo, useState } from "react";
import type { SessionInfo } from "../api.ts";
import { buildAgentRows, type AgentRow } from "../deployments.ts";
import { readUrlState, writeUrlState, type AppDetailTab, type RangeHours, type View } from "../navigation.ts";
import { sessionUrlPatch } from "../runList.ts";
import { useDeployments } from "./useDeployments.ts";
import { useTimeline } from "./useTimeline.ts";

const pollIntervalMs = 4000;

export function useManager() {
  const [view, setView] = useState(() => readUrlState().view);
  const [appTab, setAppTab] = useState(() => readUrlState().appTab);
  const [rangeHours, setRangeHours] = useState(() => readUrlState().rangeHours);
  const apps = useDeployments(view, appTab);
  const runs = useTimeline(view, apps.deployment, apps.selectDeployment);
  const { projects, deployments, showError } = apps;
  const { sessions } = runs;
  const rows = useMemo(
    () => buildAgentRows({ projects, deployments, sessions }),
    [projects, deployments, sessions],
  );

  useEffect(() => {
    document.body.dataset.view = view === "apps" && appTab !== "list" ? `app-${appTab}` : view;
    document.body.dataset.appTab = appTab;
  }, [view, appTab]);

  async function refreshAll({ keepDetail = false } = {}) {
    const { appId } = readUrlState();
    const { deployment, project } = await apps.refreshDeployments(appId);
    await runs.refreshSessions(deployment);

    const current = readUrlState();
    if (current.view === "logs" && deployment && !appId) {
      writeUrlState({ appId: deployment.id }, { replace: true });
    }
    if (!keepDetail && (current.view === "logs" || current.appTab === "logs")) {
      await apps.loadLogs(deployment, project);
    }
  }

  // Read current selections without restarting the timer on each render.
  const poll = useEffectEvent(() => {
    refreshAll({ keepDetail: true }).catch(() => {});
  });

  const restoreLocation = useEffectEvent((keepDetail: boolean) => {
    const location = readUrlState();
    // A history entry can point to a clean run, even with the error filter active.
    runs.updateErrorsOnly(false);
    runs.updateSelectedSessionId(null, location);
    setView(location.view);
    setAppTab(location.appTab);
    setRangeHours(location.rangeHours);
    refreshAll({ keepDetail }).catch((err) => showError(keepDetail ? "Navigation error" : "Startup error", err));
  });

  useEffect(() => {
    restoreLocation(false);
    const onUrlChange = () => restoreLocation(true);
    window.addEventListener("popstate", onUrlChange);
    window.addEventListener("hashchange", onUrlChange);
    const timer = window.setInterval(() => poll(), pollIntervalMs);
    return () => {
      window.removeEventListener("popstate", onUrlChange);
      window.removeEventListener("hashchange", onUrlChange);
      window.clearInterval(timer);
    };
  }, []);

  function navigate(nextView: View, requestedRun?: SessionInfo) {
    runs.updateErrorsOnly(false);
    setView(nextView);
    setAppTab("list");

    // Clearing the filter can restore a selection after an empty result.
    const session = nextView === "traces"
      ? requestedRun || runs.selectedSession || sessions[0] || null
      : null;
    if (nextView === "traces") runs.selectRun(session);
    writeUrlState({
      view: nextView,
      appTab: null,
      appId: nextView === "logs" ? undefined : null,
      ...sessionUrlPatch(session),
    });
    if (nextView === "logs") {
      refreshLogs();
    } else if (session) {
      runs.loadTimeline(session).catch((err) => showError("Trace error", err));
    }
  }

  async function openApp(row: AgentRow, tab: AppDetailTab) {
    const { deployment, project } = await apps.selectDeploymentRow(row);
    const session = tab === "runs" ? row.latestSession : null;
    if (tab === "runs") {
      runs.selectRun(session);
      if (session) await runs.loadTimeline(session);
    } else if (tab === "logs") {
      await apps.loadLogs(deployment, project);
    } else {
      await apps.loadAppDocs(project || row.project || apps.project);
      if (tab === "overview") await apps.loadDockerfile(deployment);
    }
    runs.updateErrorsOnly(false);
    setView("apps");
    setAppTab(tab);
    writeUrlState({ view: "apps", appTab: tab, appId: deployment.id, ...sessionUrlPatch(session) });
  }

  async function removeApp(row: AgentRow) {
    const confirmed = window.confirm(
      `Remove app ${row.name}? This stops the app and deletes its local manager state.`,
    );
    if (!confirmed) return;
    if (await apps.removeDeployment(row.id)) runs.selectRun(null);
    await refreshAll();
    navigate("apps");
  }

  function refreshLogs() {
    apps.loadLogs().catch((err) => showError("Logs error", err));
  }

  async function selectLogsApp(rowId: string) {
    const row = rows.find((item) => item.id === rowId);
    if (!row) return;
    const { deployment, project } = await apps.selectDeploymentRow(row);
    await apps.loadLogs(deployment, project);
    writeUrlState({ view: "logs", appId: deployment.id, ...sessionUrlPatch(null) });
  }

  async function selectSession(sessionId: string) {
    const session = sessions.find((item) => item.id === sessionId);
    if (!session) return;
    runs.selectRun(session);
    writeUrlState({ view, appTab: view === "apps" ? appTab : null, ...sessionUrlPatch(session) });
    // Leaving a pinned trace must reload the latest turn for the run.
    if (runs.runLink?.traceId) await refreshAll();
    else await runs.loadTimeline(session);
  }

  function selectRange(hours: RangeHours) {
    setRangeHours(hours);
    writeUrlState({ view: "apps", rangeHours: hours });
  }

  function chooseRun(id: string) {
    selectSession(id).catch((err) => showError("Run error", err));
  }

  function toggleErrorsOnly() {
    const nextId = runs.toggleErrorsOnly();
    if (nextId) chooseRun(nextId);
  }

  return {
    view, appTab, rangeHours, rows, apps, runs, navigate, selectRange, refreshLogs, chooseRun, toggleErrorsOnly,
    openRun: (session: SessionInfo) => navigate("traces", session),
    openApp: (row: AgentRow, tab: AppDetailTab) =>
      openApp(row, tab).catch((err) => showError(`${tab.charAt(0).toUpperCase()}${tab.slice(1)} error`, err)),
    removeApp: (row: AgentRow) => removeApp(row).catch((err) => showError("Remove error", err)),
    selectLogsApp: (id: string) => selectLogsApp(id).catch((err) => showError("Logs app error", err)),
  };
}
