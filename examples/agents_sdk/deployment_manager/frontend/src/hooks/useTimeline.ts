import { useMemo, useRef, useState } from "react";
import { apiJson, type Deployment, type SessionInfo, type TimelineEvent } from "../api.ts";
import { readUrlState, writeUrlState, type View } from "../navigation.ts";
import { findSessionByUrlState, runList, sessionTraceId, sessionUrlPatch, type RunLink } from "../runList.ts";
import { eventUrlId, selectedTimelineEvent } from "../trace.ts";

interface TimelineData {
  events: TimelineEvent[];
}

interface Timeline extends TimelineData {
  id: string;
  traceId: string;
}

export function useTimeline(currentView: View, deployment: Deployment | null) {
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null);
  const [runLink, setRunLink] = useState<RunLink | null>(readUrlState);
  const [errorsOnly, setErrorsOnly] = useState(false);
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [timelineError, setTimelineError] = useState("");
  const selectedSessionIdRef = useRef<string | null>(null);
  const errorsOnlyRef = useRef(false);
  const timelineRequest = useRef<Pick<Timeline, "id" | "traceId"> | null>(null);

  const deploymentId = deployment?.id;
  const deploymentSessions = useMemo(
    () => sessions.filter((session) => session.deployment_id === deploymentId),
    [sessions, deploymentId],
  );

  const runSessions = currentView === "traces" ? sessions : deploymentSessions;
  const { sessions: visibleRunSessions, selectedSession, errorRunCount } = useMemo(
    () => runList(runSessions, selectedSessionId, errorsOnly, runLink),
    [runSessions, selectedSessionId, errorsOnly, runLink],
  );

  // Keep the previous turn's events out of the UI while its replacement loads.
  const currentTimeline = timeline && timeline.id === selectedSession?.id && timeline.traceId === sessionTraceId(selectedSession)
    ? timeline
    : null;
  const runEvents = currentTimeline?.events ?? [];
  const selectedEvent = selectedTimelineEvent(runEvents, runLink?.eventId);
  const loadingTimeline = Boolean(selectedSession && !currentTimeline && !timelineError);

  async function refreshSessions(activeDeployment: Deployment | null) {
    const { traceId, appId } = readUrlState();
    const query = traceId ? `?trace_id=${encodeURIComponent(traceId)}` : "";
    const sessionsPayload = await apiJson<{ sessions: SessionInfo[] }>(`/api/sessions${query}`);
    const runUrl = readUrlState();
    if (runUrl.traceId !== traceId || runUrl.appId !== appId) return;
    const nextSessions = sessionsPayload.sessions;
    setSessions(nextSessions);
    if (runUrl.view !== "traces" && runUrl.appTab !== "runs") return;

    const filterActive = errorsOnlyRef.current;
    const wantsSpecificRun = Boolean(runUrl.traceId || runUrl.sessionId);
    const activeSessions = runUrl.view === "traces"
      ? nextSessions
      : nextSessions.filter((session) => session.deployment_id === activeDeployment?.id);
    const selectedByUrl = filterActive && findSessionByUrlState(activeSessions, runUrl);
    const { selectedSession: nextSelected } = runList(
      activeSessions,
      selectedSessionIdRef.current,
      filterActive,
      runUrl,
    );
    const replaceSelection = filterActive && (!selectedByUrl || selectedByUrl !== nextSelected);
    updateSelectedSessionId(nextSelected?.id || null, replaceSelection ? null : runUrl);
    if (replaceSelection || (runUrl.view === "traces" && !wantsSpecificRun && nextSelected)) {
      writeUrlState(sessionUrlPatch(nextSelected), { replace: true });
    }
    if (nextSelected) void loadTimeline(nextSelected);
  }

  function updateSelectedSessionId(sessionId: string | null, link: RunLink | null = null) {
    if (selectedSessionIdRef.current !== sessionId) {
      timelineRequest.current = null;
      setTimelineError("");
      setTimeline(null);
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
    return next && next.id !== selectedSession?.id ? next.id : null;
  }

  async function loadTimeline(session: SessionInfo) {
    // A slow timeline can span multiple polls. Share it until the run or trace changes.
    const traceId = sessionTraceId(session);
    const current = timelineRequest.current;
    if (current?.id === session.id && current.traceId === traceId) return;
    const request = { id: session.id, traceId };
    timelineRequest.current = request;
    try {
      const deploymentId = encodeURIComponent(session.deployment_id);
      const runId = encodeURIComponent(session.expense_id);
      const query = traceId ? `?trace_id=${encodeURIComponent(traceId)}` : "";
      const payload = await apiJson<TimelineData>(`/api/sessions/${deploymentId}/${runId}/timeline${query}`);
      if (request !== timelineRequest.current) return;
      setTimelineError("");
      setTimeline({ id: request.id, traceId: request.traceId, events: payload.events });
    } catch (err) {
      if (request !== timelineRequest.current) return;
      setTimeline(null);
      setTimelineError(`Unable to load events. Retrying automatically. ${err instanceof Error ? err.message : err}`);
    } finally {
      if (request === timelineRequest.current) timelineRequest.current = null;
    }
  }

  function selectRun(session: SessionInfo | null) {
    updateSelectedSessionId(session?.id ?? null);
  }

  function selectTimelineEvent(event: TimelineEvent, index: number) {
    const patch = sessionUrlPatch(selectedSession, eventUrlId(event, index));
    setRunLink(patch);
    writeUrlState(patch);
  }

  return {
    sessions, deploymentSessions, visibleRunSessions, selectedSession, runLink,
    errorsOnly, errorRunCount, runEvents, selectedEvent, loadingTimeline, timelineError,
    refreshSessions, loadTimeline, selectRun, selectTimelineEvent,
    toggleErrorsOnly, updateErrorsOnly, updateSelectedSessionId,
  };
}
