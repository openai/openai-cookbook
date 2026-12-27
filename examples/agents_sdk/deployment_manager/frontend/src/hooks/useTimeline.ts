import { useMemo, useRef, useState } from "react";
import { apiJson, getDeployment, type Deployment, type DeploymentDetail, type SessionInfo, type TimelineEvent } from "../api.ts";
import { readUrlState, writeUrlState, type View } from "../navigation.ts";
import { findSessionByUrlState, runList, sessionTraceId, sessionUrlPatch, type RunLink } from "../runList.ts";
import { eventKey, eventKeyFromUrlId, eventUrlId } from "../trace.ts";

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

export function useTimeline(
  currentView: View,
  deployment: Deployment | null,
  onDeploymentChange: (detail: DeploymentDetail) => void,
) {
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [selectedSessionId, setSelectedSessionId] = useState<string | null>(null);
  const [runLink, setRunLink] = useState<RunLink | null>(readUrlState);
  const [errorsOnly, setErrorsOnly] = useState(false);
  const [timeline, setTimeline] = useState<Timeline | null>(null);
  const [selectedEventKey, setSelectedEventKey] = useState<string | null>(null);
  const selectedSessionIdRef = useRef<string | null>(null);
  const errorsOnlyRef = useRef(false);
  const timelineRequest = useRef<TimelineRequest | null>(null);

  const deploymentId = deployment?.id;
  const deploymentSessions = useMemo(
    () => (deploymentId ? sessions.filter((session) => session.deployment_id === deploymentId) : sessions),
    [sessions, deploymentId],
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

  async function refreshSessions(activeDeployment: Deployment | null) {
    const { traceId } = readUrlState();
    const query = traceId ? `?trace_id=${encodeURIComponent(traceId)}` : "";
    const sessionsPayload = await apiJson<{ sessions: SessionInfo[] }>(`/api/sessions${query}`);
    const runUrl = readUrlState();
    if (runUrl.traceId !== traceId) return;
    const nextSessions = sessionsPayload.sessions;
    setSessions(nextSessions);
    const filterActive = errorsOnlyRef.current;
    const wantsSpecificRun = Boolean(runUrl.traceId || runUrl.sessionId);
    const activeSessions = runUrl.view === "traces" || (wantsSpecificRun && !runUrl.appId && !filterActive)
      ? nextSessions
      : activeDeployment
      ? nextSessions.filter((session) => session.deployment_id === activeDeployment.id)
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
    if (replaceSelection || (runUrl.view === "traces" && !wantsSpecificRun && nextSelected)) {
      writeUrlState(sessionUrlPatch(nextSelected), { replace: true });
    }
    if (nextSelected) {
      await loadTimeline(nextSelected, replaceSelection ? "" : runUrl.eventId, activeDeployment);
    } else {
      setTimeline(null);
      setSelectedEventKey(null);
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
    return next && next.id !== selectedSession?.id ? next.id : null;
  }

  async function loadTimeline(session: SessionInfo, eventId = "", activeDeployment = deployment) {
    // A slow timeline can span multiple polls. Share it until the run or trace changes.
    const traceId = sessionTraceId(session);
    let request = timelineRequest.current;
    if (!request || request.id !== session.id || request.traceId !== traceId) {
      const deploymentId = encodeURIComponent(session.deployment_id);
      const runId = encodeURIComponent(session.expense_id);
      const query = traceId ? `?trace_id=${encodeURIComponent(traceId)}` : "";
      request = {
        id: session.id,
        traceId,
        eventId,
        timeline: apiJson<TimelineData>(`/api/sessions/${deploymentId}/${runId}/timeline${query}`),
        detail: activeDeployment?.id !== session.deployment_id
          ? getDeployment(session.deployment_id)
          : null,
      };
      timelineRequest.current = request;
    } else {
      request.eventId = eventId;
    }
    try {
      const [payload, detailPayload] = await Promise.all([request.timeline, request.detail]);
      if (request !== timelineRequest.current) return;
      if (detailPayload) onDeploymentChange(detailPayload);
      setTimeline({ id: request.id, traceId: request.traceId, events: payload.events });
      setSelectedEventKey(eventKeyFromUrlId(payload.events, request.eventId));
    } finally {
      if (request === timelineRequest.current) timelineRequest.current = null;
    }
  }

  function selectRun(session: SessionInfo | null) {
    updateSelectedSessionId(session?.id ?? null);
    setSelectedEventKey(null);
  }

  function selectTimelineEvent(event: TimelineEvent, index: number) {
    const key = eventKey(event, index);
    setSelectedEventKey(key);
    const patch = sessionUrlPatch(selectedSession, eventUrlId(event, index));
    setRunLink(patch);
    writeUrlState(patch);
  }

  return {
    sessions, deploymentSessions, visibleRunSessions, selectedSession, runLink,
    errorsOnly, errorRunCount, runEvents, selectedEvent,
    refreshSessions, loadTimeline, selectRun, selectTimelineEvent,
    toggleErrorsOnly, updateErrorsOnly, updateSelectedSessionId,
  };
}
