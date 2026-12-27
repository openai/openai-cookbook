import { useEffect, useMemo, useRef, useState } from "react";
import { apiJson, apiText, getContainers, getDeployment } from "./api.ts";
import type {
  ContainerInfo, Deployment, DeploymentDetail, Project, ProjectDocs, SessionInfo, TimelineEvent,
} from "./api.ts";
import {
  buildAgentRows, displayDeploymentName, findDeploymentByAppId, findProjectByAppId, selectedAppRowId,
  type AgentRow, type AppSelection, type Detail, type ManagerData,
} from "./deployments.ts";
import {
  readUrlState, writeUrlState, type AppTab, type RangeHours, type UrlPatch, type View,
} from "./navigation.ts";
import { findSessionByUrlState, runList, sessionTraceId, sessionUrlPatch, type RunLink } from "./runList.ts";
import { eventKey, eventKeyFromUrlId, eventUrlId } from "./trace.ts";
import { useDetailPane } from "./hooks/useDetailPane.ts";
import { AgentsList } from "./components/AgentsList.tsx";
import { AppOverviewPanel } from "./components/AppOverview.tsx";
import { AppShell } from "./components/AppShell.tsx";
import { EventDetailPane } from "./components/EventDetails.tsx";
import { AppLogsPanel } from "./components/LogsPanel.tsx";
import { RecentRunsSummary } from "./components/RecentRunsSummary.tsx";
import { RunsPanel } from "./components/RunsPanel.tsx";
import { ManagerSystemPanel, SystemPanel } from "./components/SystemPanel.tsx";

interface ViewOptions {
  appTab?: AppTab;
  loadViewData?: boolean;
  urlPatch?: UrlPatch;
  replace?: boolean;
}

interface TimelineData {
  events: TimelineEvent[];
}

interface Timeline extends TimelineData {
  id: string;
  traceId: string;
}

interface TimelineRequest extends Pick<Timeline, "id" | "traceId"> {
  eventId: string;
  timeline: Promise<TimelineData>;
  detail: Promise<DeploymentDetail> | null;
}

function initialView() {
  return readUrlState().view;
}

function initialAppTab() {
  return readUrlState().appTab;
}

function appIdForSelection(
  selected: AppSelection,
  row: AgentRow | null,
  fallbackDeployment: Deployment | null,
  fallbackProject: Project | null,
) {
  return selected?.deployment?.id
    || row?.deployment?.id
    || selected?.project?.id
    || row?.project?.id
    || fallbackDeployment?.id
    || fallbackProject?.id
    || "";
}

export function App() {
  const [project, setProject] = useState<Project | null>(null);
  const [projects, setProjects] = useState<Project[]>([]);
  const [deployment, setDeployment] = useState<Deployment | null>(null);
  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null);
  const [runLink, setRunLink] = useState<RunLink | null>(readUrlState);
  const [errorsOnly, setErrorsOnly] = useState(false);
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [containers, setContainers] = useState<ContainerInfo[]>([]);
  const [containerCounts, setContainerCounts] = useState<ManagerData["containerCounts"]>({});
  const [appDocs, setAppDocs] = useState<ProjectDocs | null>(null);
  const [dockerfileText, setDockerfileText] = useState("");
  const [currentView, setCurrentView] = useState(initialView());
  const [currentAppTab, setCurrentAppTab] = useState(initialAppTab());
  const [runActivityRange, setRunActivityRange] = useState(() => readUrlState().rangeHours);
  const [selectedEventKey, setSelectedEventKey] = useState<string | null>(null);
  const [managerOnline, setManagerOnline] = useState(false);
  const [detail, setDetail] = useState<Detail>({ title: "App logs", text: "", format: "text" });
  const selectedSessionIdRef = useRef<string | null>(null);
  const errorsOnlyRef = useRef(false);
  const timelineRequest = useRef<TimelineRequest | null>(null);
  const deploymentIdRef = useRef<string | null>(null);
  const currentViewRef = useRef(currentView);
  const currentAppTabRef = useRef(currentAppTab);

  const deploymentSessions = useMemo(
    () => (deployment ? sessions.filter((session) => session.deployment_id === deployment.id) : sessions),
    [sessions, deployment?.id],
  );

  const runSessions = currentView === "traces" ? sessions : deploymentSessions;
  const { sessions: visibleRunSessions, selectedSession, errorRunCount } = useMemo(
    () => runList(runSessions, selectedSessionId, errorsOnly, runLink),
    [runSessions, selectedSessionId, errorsOnly, runLink],
  );

  // Keep the previous turn's events out of the UI while its replacement loads.
  const runEvents = timeline && timeline.id === selectedSession?.id && timeline.traceId === sessionTraceId(selectedSession)
    ? timeline.events
    : [];

  const selectedEvent = useMemo(
    () => runEvents.find((event, index) => eventKey(event, index) === selectedEventKey) || runEvents[0] || null,
    [runEvents, selectedEventKey],
  );

  const agentRows = useMemo(
    () => buildAgentRows({ projects, deployments, sessions }),
    [projects, deployments, sessions],
  );

  useEffect(() => {
    const bodyView = currentView === "apps" && currentAppTab !== "list" ? `app-${currentAppTab}` : currentView;
    document.body.dataset.view = bodyView;
    document.body.dataset.appTab = currentAppTab;
    currentViewRef.current = currentView;
    currentAppTabRef.current = currentAppTab;
  }, [currentView, currentAppTab]);

  useEffect(() => {
    selectedSessionIdRef.current = selectedSessionId;
  }, [selectedSessionId]);

  useEffect(() => {
    deploymentIdRef.current = deployment?.id || null;
  }, [deployment?.id]);

  useEffect(() => {
    applyUrlState().catch((err) => showError("Startup error", err));
    const onUrlChange = () => {
      applyUrlState({ keepDetail: true }).catch((err) => showError("Navigation error", err));
    };
    window.addEventListener("popstate", onUrlChange);
    window.addEventListener("hashchange", onUrlChange);
    const timer = window.setInterval(() => {
      refreshAll({ keepDetail: true, urlState: readUrlState() }).catch(() => {});
    }, 4000);
    return () => {
      window.removeEventListener("popstate", onUrlChange);
      window.removeEventListener("hashchange", onUrlChange);
      window.clearInterval(timer);
    };
  }, []);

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

  async function applyUrlState({ keepDetail = false } = {}) {
    const urlState = readUrlState();
    // History navigation should open the requested run, even when it is clean.
    updateErrorsOnly(false);
    updateSelectedSessionId(null, urlState);
    const nextView = urlState.view;
    const nextAppTab = nextView === "apps" ? urlState.appTab : "list";
    currentViewRef.current = nextView;
    currentAppTabRef.current = nextAppTab;
    setCurrentView(nextView);
    setCurrentAppTab(nextAppTab);
    setRunActivityRange(urlState.rangeHours);
    await refreshAll({ keepDetail, urlState });
  }

  async function refreshAll({ keepDetail = false, urlState = readUrlState() } = {}) {
    let latestDeployment = null;
    let latestProject = null;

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
    const urlDeployment = findDeploymentByAppId(deploymentPayload.deployments, urlState.appId);
    latestDeployment = urlState.appId
      ? urlDeployment
      : deploymentPayload.deployments.find((item) => item.id === deploymentIdRef.current)
        || deploymentPayload.deployments.at(-1)
        || null;
    if (latestDeployment) {
      const detailPayload = await getDeployment(latestDeployment.id);
      latestDeployment = detailPayload.deployment;
      latestProject = detailPayload.project;
      deploymentIdRef.current = latestDeployment.id;
      setDeployment(latestDeployment);
      setProject(latestProject);
    } else {
      latestProject = findProjectByAppId(projectPayload.projects, urlState.appId) || projectPayload.projects[0] || null;
      deploymentIdRef.current = null;
      setDeployment(null);
      setProject(latestProject);
      setContainers([]);
    }

    if (latestDeployment) {
      const containerPayload = await getContainers(latestDeployment.id);
      setContainers(containerPayload.containers);
    }

    const { traceId } = readUrlState();
    const query = traceId ? `?trace_id=${encodeURIComponent(traceId)}` : "";
    const sessionsPayload = await apiJson<{ sessions: SessionInfo[] }>(`/api/sessions${query}`);
    const runUrl = readUrlState();
    if (runUrl.traceId !== traceId) return;
    const nextSessions = sessionsPayload.sessions;
    setSessions(nextSessions);
    const filterActive = errorsOnlyRef.current;
    const wantsSpecificRun = Boolean(runUrl.traceId || runUrl.sessionId);
    const activeSessions = currentViewRef.current === "traces" || (wantsSpecificRun && !runUrl.appId && !filterActive)
      ? nextSessions
      : latestDeployment
      ? nextSessions.filter((session) => session.deployment_id === latestDeployment.id)
      : nextSessions;
    const selectedByUrl = filterActive && findSessionByUrlState(activeSessions, runUrl);
    const { selectedSession: nextSelected } = runList(
      activeSessions,
      selectedSessionIdRef.current,
      filterActive,
      runUrl,
    );
    const replaceSelection = filterActive && (!selectedByUrl || selectedByUrl !== nextSelected);
    updateSelectedSessionId(nextSelected?.id || null, replaceSelection ? null : runUrl);
    if (replaceSelection || (currentViewRef.current === "traces" && !wantsSpecificRun && nextSelected)) {
      writeUrlState(sessionUrlPatch(nextSelected), { replace: true });
    }
    if (nextSelected) {
      await loadTimeline(nextSelected, { eventId: replaceSelection ? "" : runUrl.eventId });
    } else {
      setTimeline(null);
      setSelectedEventKey(null);
    }

    const showingLogs =
      currentViewRef.current === "logs"
      || (currentViewRef.current === "apps" && currentAppTabRef.current === "logs");
    if (currentViewRef.current === "logs" && latestDeployment && !urlState.appId) {
      writeUrlState({ view: "logs", appId: latestDeployment.id }, { replace: true });
    }
    if (showingLogs && !keepDetail) {
      await loadLogs(latestDeployment, latestProject);
    }
  }

  function updateSelectedSessionId(sessionId: string | null, link: RunLink | null = null) {
    if (selectedSessionIdRef.current !== sessionId) {
      timelineRequest.current = null;
      setTimeline(null);
      setSelectedEventKey(null);
    }
    selectedSessionIdRef.current = sessionId;
    setSelectedSessionId(sessionId);
    setRunLink(link);
  }

  function updateErrorsOnly(active: boolean) {
    errorsOnlyRef.current = active;
    setErrorsOnly(active);
  }

  function toggleErrorsOnly() {
    const { selectedSession: next } = runList(runSessions, selectedSessionId, !errorsOnly);
    updateErrorsOnly(!errorsOnly);
    if (next && next.id !== selectedSession?.id) {
      selectSession(next.id).catch((err) => showError("Run error", err));
    }
  }

  function showError(title: string, err: unknown) {
    setDetail({ title, text: err instanceof Error ? err.message : String(err), format: "text" });
  }

  function switchView(
    view: View,
    { appTab = "list", loadViewData = true, urlPatch = {}, replace = false }: ViewOptions = {},
  ) {
    updateErrorsOnly(false);
    const nextView = view;
    const nextAppTab = nextView === "apps" ? appTab : "list";
    // Clearing the filter can restore a selection even when the previous list was empty.
    const traceSession = nextView === "traces"
      ? findSessionByUrlState(sessions, urlPatch) || selectedSession || sessions[0]
      : null;
    if (nextView === "traces") updateSelectedSessionId(traceSession?.id || null);
    currentViewRef.current = nextView;
    currentAppTabRef.current = nextAppTab;
    setCurrentView(nextView);
    setCurrentAppTab(nextAppTab);
    writeUrlState(
      {
        view: nextView,
        appTab: nextView === "apps" && nextAppTab !== "list" ? nextAppTab : null,
        ...(nextView === "apps" && nextAppTab === "list" ? { appId: null } : {}),
        ...(nextView === "apps" || nextView === "logs" ? {} : { appId: null }),
        ...(nextView === "traces" || (nextView === "apps" && nextAppTab === "runs")
          ? {}
          : { traceId: null, sessionId: null, eventId: null }),
        ...(nextView === "traces" ? sessionUrlPatch(traceSession) : {}),
        ...urlPatch,
      },
      { replace },
    );
    if (loadViewData && nextView === "logs") {
      loadLogs().catch((err) => showError("Logs error", err));
    } else if (loadViewData && nextView === "apps" && nextAppTab === "logs") {
      loadLogs().catch((err) => showError("Logs error", err));
    } else if (loadViewData && traceSession) {
      loadTimeline(traceSession).catch((err) => showError("Trace error", err));
    }
  }

  async function selectDeploymentRow(row: AgentRow) {
    if (!row.deployment) {
      deploymentIdRef.current = null;
      setDeployment(null);
      setProject(row.project || null);
      setContainers([]);
      setDetail({ title: row.name, text: JSON.stringify(row.project || row, null, 2), format: "json" });
      return { deployment: null, project: row.project || null };
    }
    const detailPayload = await getDeployment(row.deployment.id);
    deploymentIdRef.current = detailPayload.deployment.id;
    setDeployment(detailPayload.deployment);
    setProject(detailPayload.project);
    setDetail({
      title: displayDeploymentName(detailPayload.deployment, detailPayload.project),
      text: JSON.stringify(
        {
          deployment: detailPayload.deployment,
          project: detailPayload.project,
        },
        null,
        2,
      ),
      format: "json",
    });
    const containerPayload = await getContainers(row.deployment.id);
    setContainers(containerPayload.containers);
    return detailPayload;
  }

  async function openRuns(row: AgentRow | null = null) {
    const selected = row ? await selectDeploymentRow(row) : { deployment, project };
    const activeDeploymentId = row
      ? selected?.deployment?.id || row?.deployment?.id || null
      : deployment?.id;
    const activeSessions = activeDeploymentId
      ? sessions.filter((session) => session.deployment_id === activeDeploymentId)
      : row
        ? []
        : sessions;
    const nextSession = row?.latestSession || activeSessions[0] || null;
    updateSelectedSessionId(nextSession?.id || null);
    setSelectedEventKey(null);
    if (nextSession) {
      await loadTimeline(nextSession);
    } else {
      setTimeline(null);
    }
    switchView("apps", {
      appTab: "runs",
      urlPatch: {
        appId: appIdForSelection(selected, row, deployment, project),
        ...sessionUrlPatch(nextSession),
      },
    });
  }

  async function openLogs(row: AgentRow | null = null) {
    const selected = row ? await selectDeploymentRow(row) : { deployment, project };
    const activeDeployment = row ? selected?.deployment || row?.deployment || null : deployment;
    const activeProject = row ? selected?.project || row?.project || null : project;
    await loadLogs(activeDeployment, activeProject);
    switchView("apps", {
      appTab: "logs",
      loadViewData: false,
      urlPatch: {
        appId: appIdForSelection(selected, row, deployment, project),
        traceId: null,
        sessionId: null,
        eventId: null,
      },
    });
  }

  async function selectLogsApp(rowId: string) {
    const row = agentRows.find((item) => item.id === rowId);
    if (!row) return;
    const selected = await selectDeploymentRow(row);
    await loadLogs(selected?.deployment || row.deployment || null, selected?.project || row.project || null);
    writeUrlState({
      view: "logs",
      appId: appIdForSelection(selected, row, deployment, project),
      traceId: null,
      sessionId: null,
      eventId: null,
    });
  }

  async function openSystem(row: AgentRow | null = null) {
    const selected = row ? await selectDeploymentRow(row) : { deployment, project };
    await loadAppDocs(selected?.project || row?.project || project);
    switchView(row ? "apps" : "system", {
      appTab: row ? "system" : "list",
      urlPatch: row
        ? {
            appId: appIdForSelection(selected, row, deployment, project),
            traceId: null,
            sessionId: null,
            eventId: null,
          }
        : { traceId: null, sessionId: null, eventId: null },
    });
  }

  async function openOverview(row: AgentRow | null = null) {
    const selected = row ? await selectDeploymentRow(row) : { deployment, project };
    await loadAppDocs(selected?.project || row?.project || project);
    await loadDockerfile(selected?.deployment || row?.deployment || deployment);
    switchView("apps", {
      appTab: "overview",
      urlPatch: {
        appId: appIdForSelection(selected, row, deployment, project),
        traceId: null,
        sessionId: null,
        eventId: null,
      },
    });
  }

  async function removeDeployment(row: AgentRow) {
    if (!row?.deployment) return;
    const confirmed = window.confirm(
      `Remove app ${row.name}? This stops the app and deletes its local manager state.`,
    );
    if (!confirmed) return;
    await apiJson(`/api/deployments/${row.deployment.id}`, { method: "DELETE" });
    if (deploymentIdRef.current === row.deployment.id) {
      deploymentIdRef.current = null;
      setDeployment(null);
      setProject(null);
      updateSelectedSessionId(null);
      setTimeline(null);
      setContainers([]);
    }
    await refreshAll();
    switchView("apps");
  }

  function openRunSession(session: SessionInfo) {
    if (!session) return;
    setSelectedEventKey(null);
    switchView("traces", { urlPatch: sessionUrlPatch(session) });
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

  async function loadTimeline(session: SessionInfo, { eventId = "" } = {}) {
    const activeSession = session || selectedSession;
    if (!activeSession) return;
    // A slow timeline can span multiple polls. Share it until the run or trace changes.
    const traceId = sessionTraceId(activeSession);
    let request = timelineRequest.current;
    if (!request || request.id !== activeSession.id || request.traceId !== traceId) {
      const deploymentId = encodeURIComponent(activeSession.deployment_id);
      const runId = encodeURIComponent(activeSession.expense_id);
      const query = traceId ? `?trace_id=${encodeURIComponent(traceId)}` : "";
      request = {
        id: activeSession.id,
        traceId,
        eventId,
        timeline: apiJson<TimelineData>(`/api/sessions/${deploymentId}/${runId}/timeline${query}`),
        detail: deployment?.id !== activeSession.deployment_id
          ? getDeployment(activeSession.deployment_id)
          : null,
      };
      timelineRequest.current = request;
    } else {
      request.eventId = eventId;
    }
    try {
      const [payload, detailPayload] = await Promise.all([request.timeline, request.detail]);
      if (request !== timelineRequest.current) return;
      if (detailPayload) {
        setDeployment(detailPayload.deployment);
        setProject(detailPayload.project);
        deploymentIdRef.current = detailPayload.deployment.id;
      }
      setTimeline({ id: request.id, traceId: request.traceId, events: payload.events });
      setSelectedEventKey(eventKeyFromUrlId(payload.events, request.eventId));
    } finally {
      if (request === timelineRequest.current) timelineRequest.current = null;
    }
  }

  async function selectSession(sessionId: string) {
    const session = sessions.find((item) => item.id === sessionId);
    updateSelectedSessionId(sessionId);
    setSelectedEventKey(null);
    if (session) {
      writeUrlState({
        view: currentViewRef.current,
        appTab: currentViewRef.current === "apps" ? currentAppTabRef.current : null,
        ...sessionUrlPatch(session),
      });
      if (runLink?.traceId) {
        await refreshAll();
      } else {
        await loadTimeline(session);
      }
    }
  }

  function selectTimelineEvent(event: TimelineEvent, index: number) {
    const key = eventKey(event, index);
    setSelectedEventKey(key);
    const patch = sessionUrlPatch(selectedSession, eventUrlId(event, index));
    setRunLink(patch);
    writeUrlState(patch);
  }

  function selectRunActivityRange(hours: RangeHours) {
    setRunActivityRange(hours);
    writeUrlState({ view: "apps", rangeHours: hours });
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
  const isAppDetail = currentView === "apps" && currentAppTab !== "list";
  const hasResizableDetailPane = currentView === "traces" || (currentView === "apps" && currentAppTab === "runs");
  const { workspaceStyle, detailResizeHandleProps } = useDetailPane(hasResizableDetailPane);
  const pageMeta = currentView === "apps"
    ? `${agentRows.length} apps / ${deployments.length} deployments / local manager`
    : currentView === "traces"
      ? `${sessions.length} runs / ${sessions.filter((session) => session.trace_id).length} traced`
      : currentView === "logs"
        ? deployment
          ? `${displayDeploymentName(deployment, project)} / ${deployment.id}`
          : "Select an app to inspect logs"
      : `${deployments.length} deployments / ${Object.values(containerCounts).filter((count) => count !== null).reduce((sum, count) => sum + count, 0)} containers`;
  const runtimeUrl = deployment?.app_url || project?.app_url;

  return (
    <AppShell
      currentView={currentView}
      pageMeta={pageMeta}
      managerOnline={managerOnline}
      onNavigate={switchView}
      workspaceStyle={workspaceStyle}
    >
    {currentView === "apps" && (
      <>
        <AgentsList
          rows={agentRows}
          selectedDeployment={isAppDetail ? deployment : null}
          selectedProject={isAppDetail ? project : null}
          activeTab={isAppDetail ? currentAppTab : "list"}
          onOpen={(row, tab) => {
            const open = { overview: openOverview, runs: openRuns, logs: openLogs, system: openSystem };
            open[tab](row).catch((err) => showError(`${tab} error`, err));
          }}
          onRemoveDeployment={(row) => {
            removeDeployment(row).catch((err) => showError("Remove error", err));
          }}
        />

        {isAppDetail ? (
          <>
            {currentAppTab === "overview" && (
              <AppOverviewPanel
                project={project}
                deployment={deployment}
                docs={appDocs}
                dockerfile={dockerfileText}
                sessions={deploymentSessions}
                onOpenRun={openRunSession}
              />
            )}

            {currentAppTab === "runs" && (
              <>
                <RunsPanel
                  hasRunLink={Boolean(runLink?.traceId || runLink?.sessionId)}
                  selectedSession={selectedSession}
                  sessions={visibleRunSessions}
                  errorsOnly={errorsOnly}
                  errorRunCount={errorRunCount}
                  onToggleErrorsOnly={toggleErrorsOnly}
                  events={runEvents}
                  selectedEvent={selectedEvent}
                  onSelectEvent={selectTimelineEvent}
                  onSelectSession={(sessionId) => selectSession(sessionId).catch((err) => showError("Run error", err))}
                />
                <EventDetailPane event={selectedEvent} resizeHandleProps={detailResizeHandleProps} />
              </>
            )}

            {currentAppTab === "logs" && (
              <AppLogsPanel
                detail={detail}
                deployment={deployment}
                project={project}
                onRefresh={() => loadLogs().catch((err) => showError("Logs error", err))}
              />
            )}

            {currentAppTab === "system" && (
              <SystemPanel
                project={project}
                deployment={deployment}
                containers={containers}
                runtimeUrl={runtimeUrl}
                managerOnline={managerOnline}
              />
            )}
          </>
        ) : (
          <RecentRunsSummary
            appRows={agentRows}
            sessions={sessions}
            rangeHours={runActivityRange}
            onRangeChange={selectRunActivityRange}
            onOpenRun={openRunSession}
          />
        )}
      </>
    )}

    {currentView === "traces" && (
      <>
        <RunsPanel
          hasRunLink={Boolean(runLink?.traceId || runLink?.sessionId)}
          selectedSession={selectedSession}
          sessions={visibleRunSessions}
          errorsOnly={errorsOnly}
          errorRunCount={errorRunCount}
          onToggleErrorsOnly={toggleErrorsOnly}
          events={runEvents}
          selectedEvent={selectedEvent}
          onSelectEvent={selectTimelineEvent}
          onSelectSession={(sessionId) => selectSession(sessionId).catch((err) => showError("Run error", err))}
        />
        <EventDetailPane event={selectedEvent} resizeHandleProps={detailResizeHandleProps} />
      </>
    )}

    {currentView === "logs" && (
      <AppLogsPanel
        detail={detail}
        deployment={deployment}
        project={project}
        appRows={agentRows}
        selectedAppId={selectedAppRowId(agentRows, deployment, project)}
        onSelectApp={(rowId) => selectLogsApp(rowId).catch((err) => showError("Logs app error", err))}
        onRefresh={() => loadLogs().catch((err) => showError("Logs error", err))}
      />
    )}

    {currentView === "system" && (
      <ManagerSystemPanel
        managerOnline={managerOnline}
        projects={projects}
        deployments={deployments}
        sessions={sessions}
        containerCounts={containerCounts}
      />
    )}
    </AppShell>
  );
}
