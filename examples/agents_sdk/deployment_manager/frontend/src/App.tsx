import { AgentsList } from "./components/AgentsList.tsx";
import { AppOverviewPanel } from "./components/AppOverview.tsx";
import { AppShell } from "./components/AppShell.tsx";
import { EventDetailPane } from "./components/EventDetails.tsx";
import { AppLogsPanel } from "./components/LogsPanel.tsx";
import { RecentRunsSummary } from "./components/RecentRunsSummary.tsx";
import { RunsPanel } from "./components/RunsPanel.tsx";
import { ManagerSystemPanel, SystemPanel } from "./components/SystemPanel.tsx";
import { displayDeploymentName } from "./deployments.ts";
import { useDetailPane } from "./hooks/useDetailPane.ts";
import { useManager } from "./hooks/useManager.ts";

export function App() {
  const manager = useManager();
  const { view, appTab, rows, apps, runs } = manager;
  const { project, deployment, deployments, containerCounts, managerOnline } = apps;
  const { sessions } = runs;
  const isAppDetail = view === "apps" && appTab !== "list";
  const showRuns = view === "traces" || (appTab === "runs" && Boolean(deployment));
  const { workspaceStyle, detailResizeHandleProps } = useDetailPane(showRuns);

  return (
    <AppShell
      currentView={view}
      pageMeta={pageMeta(manager)}
      loading={manager.loading}
      error={manager.error}
      managerOnline={managerOnline}
      onNavigate={manager.navigate}
      workspaceStyle={workspaceStyle}
    >
      {view === "apps" && (
        <AgentsList
          rows={rows}
          selectedDeployment={isAppDetail ? deployment : null}
          activeTab={appTab}
          onOpen={manager.openApp}
          onRemoveDeployment={manager.removeApp}
        />
      )}

      {view === "apps" && appTab === "list" && (
        <RecentRunsSummary
          appRows={rows}
          sessions={sessions}
          rangeHours={manager.rangeHours}
          onRangeChange={manager.selectRange}
          onOpenRun={manager.openRun}
        />
      )}

      {isAppDetail && !deployment && (
        <div className="run-empty" role="status">App unavailable. Choose another app.</div>
      )}

      {appTab === "overview" && deployment && (
        <AppOverviewPanel
          project={project}
          deployment={deployment}
          key={deployment.id}
          sessions={runs.deploymentSessions}
          onOpenRun={manager.openRun}
        />
      )}

      {showRuns && (
        <>
          <RunsPanel
            hasRunLink={Boolean(runs.runLink?.traceId || runs.runLink?.sessionId)}
            selectedSession={runs.selectedSession}
            sessions={runs.visibleRunSessions}
            errorsOnly={runs.errorsOnly}
            errorRunCount={runs.errorRunCount}
            onToggleErrorsOnly={manager.toggleErrorsOnly}
            loading={runs.loadingTimeline}
            error={runs.timelineError}
            events={runs.runEvents}
            selectedEvent={runs.selectedEvent}
            onSelectEvent={runs.selectTimelineEvent}
            onSelectSession={manager.chooseRun}
          />
          <EventDetailPane
            event={runs.selectedEvent}
            missingEvent={Boolean(runs.runLink?.eventId && runs.runEvents.length && !runs.selectedEvent)}
            resizeHandleProps={detailResizeHandleProps}
          />
        </>
      )}

      {(view === "logs" || (appTab === "logs" && deployment)) && (
        <AppLogsPanel
          key={deployment?.id}
          deployment={deployment}
          project={project}
          appRows={rows}
          onSelectApp={view === "logs" ? manager.selectLogsApp : undefined}
        />
      )}

      {appTab === "system" && deployment && (
        <SystemPanel
          project={project}
          deployment={deployment}
          containers={apps.containers}
          runtimeUrl={deployment?.app_url || project?.app_url}
          managerOnline={managerOnline}
        />
      )}

      {view === "system" && (
        <ManagerSystemPanel
          managerOnline={managerOnline}
          projects={apps.projects}
          deployments={deployments}
          sessions={sessions}
          containerCounts={containerCounts}
        />
      )}
    </AppShell>
  );
}

function pageMeta({ view, apps, rows, runs }: ReturnType<typeof useManager>) {
  const { deployments, deployment, project, containerCounts } = apps;
  const { sessions } = runs;
  switch (view) {
    case "apps":
      return `${rows.length} apps / ${deployments.length} deployments / local manager`;
    case "traces":
      return `${sessions.length} runs / ${sessions.filter((session) => session.trace_id).length} traced`;
    case "logs":
      return deployment
        ? `${displayDeploymentName(deployment, project)} / ${deployment.id}`
        : "Select an app to inspect logs";
    case "system": {
      const total = Object.values(containerCounts).reduce<number>((sum, count) => sum + (count ?? 0), 0);
      return `${deployments.length} deployments / ${total} containers`;
    }
  }
}
