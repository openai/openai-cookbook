import { useEffect, useEffectEvent, useMemo, useRef, useState } from "react";
import { apiJson, type SessionInfo } from "../api.ts";
import { buildAgentRows, findDeploymentByAppId, type AgentRow } from "../deployments.ts";
import { readUrlState, writeUrlState, type AppDetailTab, type RangeHours, type View } from "../navigation.ts";
import { sessionUrlPatch } from "../runList.ts";
import { useDeployments } from "./useDeployments.ts";
import { useTimeline } from "./useTimeline.ts";

const pollIntervalMs = 4000;

export function useManager() {
  const [{ view, appTab, appId, rangeHours }, setLocation] = useState(readUrlState);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [removeError, setRemoveError] = useState("");
  const refreshing = useRef(false);
  const refreshPending = useRef(false);
  const apps = useDeployments(appId);
  const runs = useTimeline(view, apps.deployment);
  const { projects, deployments } = apps;
  const { sessions } = runs;
  const rows = useMemo(
    () => buildAgentRows({ projects, deployments, sessions }),
    [projects, deployments, sessions],
  );

  useEffect(() => {
    document.body.dataset.view = view === "apps" && appTab !== "list" ? `app-${appTab}` : view;
    document.body.dataset.appTab = appTab;
  }, [view, appTab]);

  async function refreshAll() {
    if (refreshing.current) {
      refreshPending.current = true;
      return;
    }
    refreshing.current = true;
    try {
      const deployments = await apps.refreshDeployments();
      // A user can switch apps while the manager is responding.
      const current = readUrlState();
      const deployment = findDeploymentByAppId(deployments, current.appId);
      if (current.view === "logs" && deployment && !current.appId) {
        writeUrlState({ appId: deployment.id }, { replace: true });
        setLocation(readUrlState());
      }
      await runs.refreshSessions(deployment);
      setError("");
      setLoading(false);
    } catch (err) {
      setError(`Unable to refresh the manager. Retrying automatically. ${err instanceof Error ? err.message : err}`);
    } finally {
      refreshing.current = false;
      if (refreshPending.current) {
        refreshPending.current = false;
        void refreshAll();
      }
    }
  }

  const poll = useEffectEvent(() => {
    if (!refreshing.current) void refreshAll();
  });

  function restoreLocation() {
    const location = readUrlState();
    // A history entry can point to a clean run, even with the error filter active.
    runs.updateErrorsOnly(false);
    runs.updateSelectedSessionId(null, location);
    setRemoveError("");
    setLocation(location);
    void refreshAll();
  }

  const onHistoryChange = useEffectEvent(restoreLocation);
  useEffect(() => {
    poll();
    const onUrlChange = () => onHistoryChange();
    window.addEventListener("popstate", onUrlChange);
    window.addEventListener("hashchange", onUrlChange);
    const timer = window.setInterval(() => poll(), pollIntervalMs);
    return () => {
      window.removeEventListener("popstate", onUrlChange);
      window.removeEventListener("hashchange", onUrlChange);
      window.clearInterval(timer);
    };
  }, []);

  function showView(session: SessionInfo | null) {
    runs.updateErrorsOnly(false);
    runs.selectRun(session);
    setRemoveError("");
    setLocation(readUrlState());
    if (session) void runs.loadTimeline(session);
  }

  function navigate(nextView: View, requestedRun?: SessionInfo) {
    const currentRun = view === "traces" || appTab === "runs" ? runs.selectedSession : null;
    const session = nextView === "traces" ? requestedRun ?? currentRun ?? sessions[0] ?? null : null;
    const logApp = currentRun?.deployment_id ?? apps.deployment?.id;
    writeUrlState({
      view: nextView,
      appTab: null,
      appId: nextView === "logs" ? logApp ?? null : null,
      ...sessionUrlPatch(session),
    });
    showView(session);
  }

  function openApp(row: AgentRow, tab: AppDetailTab) {
    const session = tab === "runs" ? row.latestSession : null;
    writeUrlState({ view: "apps", appTab: tab, appId: row.id, ...sessionUrlPatch(session) });
    showView(session);
  }

  async function removeApp(row: AgentRow) {
    const confirmed = window.confirm(
      `Remove app ${row.name}? This stops the app and deletes its local manager state.`,
    );
    if (!confirmed) return;
    try {
      await apiJson(`/api/deployments/${row.id}`, { method: "DELETE" });
      if (readUrlState().appId === row.id) navigate("apps");
      setRemoveError("");
      await refreshAll();
    } catch (err) {
      setRemoveError(`Unable to remove ${row.name}. ${err instanceof Error ? err.message : err}`);
    }
  }

  function selectLogsApp(id: string) {
    writeUrlState({ view: "logs", appId: id, ...sessionUrlPatch(null) });
    setLocation(readUrlState());
  }

  function chooseRun(sessionId: string) {
    const session = sessions.find((item) => item.id === sessionId);
    if (!session) return;
    runs.selectRun(session);
    writeUrlState({ view, appTab: view === "apps" ? appTab : null, ...sessionUrlPatch(session) });
    // Leaving a pinned trace must reload the latest turn for the run.
    if (runs.runLink?.traceId) void refreshAll();
    else void runs.loadTimeline(session);
  }

  function selectRange(hours: RangeHours) {
    writeUrlState({ view: "apps", rangeHours: hours });
    setLocation(readUrlState());
  }

  function toggleErrorsOnly() {
    const nextId = runs.toggleErrorsOnly();
    if (nextId) chooseRun(nextId);
  }

  return {
    view, appTab, rangeHours, rows, apps, runs, loading, error: removeError || error,
    navigate, selectRange, chooseRun, toggleErrorsOnly, openApp, removeApp, selectLogsApp,
    openRun: (session: SessionInfo) => navigate("traces", session),
  };
}
