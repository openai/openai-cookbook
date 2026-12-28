import { useEffect, useMemo, useState, type CSSProperties, type MouseEvent } from "react";
import { ChevronRight, CircleAlert, Download, ExternalLink } from "lucide-react";
import type { SessionInfo, TimelineEvent } from "../api.ts";
import { errorLabel, runId } from "../runList.ts";
import {
  buildSpanTiming,
  buildTraceTree,
  defaultSpanTiming,
  eventKey,
  findTraceId,
  flattenTraceTree,
  formatDurationBetween,
  formatShortDate,
  formatSpanDuration,
  formatTraceTime,
  shortId,
  spanRowTitle,
  traceClass,
  traceLabel,
} from "../trace.ts";
import { exportRunTraceJson, traceEventsForExport } from "../traceExport.ts";

interface SessionPickerProps {
  sessions: SessionInfo[];
  selectedSession: SessionInfo | null;
  onSelectSession: (sessionId: string) => void;
}

export function RunsPanel({
  errorsOnly,
  errorRunCount,
  onToggleErrorsOnly,
  hasRunLink,
  loading,
  error,
  selectedSession,
  sessions,
  events,
  selectedEvent,
  onSelectEvent,
  onSelectSession,
}: SessionPickerProps & {
  errorsOnly: boolean;
  errorRunCount: number;
  onToggleErrorsOnly: () => void;
  hasRunLink: boolean;
  loading: boolean;
  error: string;
  events: TimelineEvent[];
  selectedEvent: TimelineEvent | null;
  onSelectEvent: (event: TimelineEvent, index: number) => void;
}) {
  const [collapsedTraceNodes, setCollapsedTraceNodes] = useState(() => new Set<string>());
  const traceId = findTraceId(selectedSession, events);
  const traceUrl = traceId ? `https://platform.openai.com/traces/trace?trace_id=${encodeURIComponent(traceId)}` : "";
  const canExportTrace = Boolean(selectedSession && traceEventsForExport(selectedSession, events).length);
  const traceTree = useMemo(() => buildTraceTree(events), [events]);
  const traceRows = useMemo(
    () => flattenTraceTree(traceTree, collapsedTraceNodes),
    [traceTree, collapsedTraceNodes],
  );
  const spanTimingByKey = useMemo(() => buildSpanTiming(events), [events]);
  const runStartedAt = events[0]?.timestamp || selectedSession?.started_at;
  const runEndedAt = events.at(-1)?.timestamp || selectedSession?.updated_at;
  const overviewItems = [
    ["Agent", selectedSession?.project_name || selectedSession?.deployment_name || "-"],
    ["Environment", selectedSession?.deployment_name || selectedSession?.deployment_id || "-"],
    ["Date", formatShortDate(runStartedAt)],
    ["Duration", formatDurationBetween(runStartedAt, runEndedAt)],
    ["Events", String(events.length || selectedSession?.event_count || 0)],
    ["Status", selectedSession?.status || "-"],
    ["Trace ID", shortId(traceId || selectedSession?.id || "")],
  ];

  useEffect(() => {
    setCollapsedTraceNodes(new Set());
  }, [selectedSession?.id, traceId]);

  function toggleTraceNode(nodeId: string) {
    setCollapsedTraceNodes((collapsed) => {
      const next = new Set(collapsed);
      if (next.has(nodeId)) {
        next.delete(nodeId);
      } else {
        next.add(nodeId);
      }
      return next;
    });
  }

  return (
    <section className="trace-panel primary-section">
      <div className="panel-head">
        <div className="run-selector-block">
          <p className="eyebrow">Traces</p>
          <SessionSelect sessions={sessions} selectedSession={selectedSession} onSelectSession={onSelectSession} />
        </div>
        <div className="trace-head-actions">
          <button
            type="button"
            className="ghost trace-icon-button errors-toggle"
            aria-pressed={errorsOnly}
            disabled={!errorsOnly && !errorRunCount}
            title={`Runs with errors: ${errorRunCount}`}
            onClick={onToggleErrorsOnly}
          >
            <CircleAlert aria-hidden="true" size={15} strokeWidth={1.8} />
            Errors only
          </button>
          <button
            type="button"
            className="ghost trace-icon-button"
            disabled={!canExportTrace}
            title={canExportTrace ? "Export this run's trace spans as JSON." : "This run does not have trace spans to export."}
            onClick={() => exportRunTraceJson(selectedSession, events)}
          >
            <Download aria-hidden="true" size={15} strokeWidth={1.8} />
            Export JSON
          </button>
          {traceUrl ? (
            <button type="button" className="ghost trace-icon-button" onClick={(event) => openExternalUrl(event, traceUrl)}>
              <ExternalLink aria-hidden="true" size={15} strokeWidth={1.8} />
              View on OpenAI platform
            </button>
          ) : (
            <span className="ghost disabled" title="This run does not have a platform trace id yet.">
              No platform trace
            </span>
          )}
        </div>
      </div>
      <SessionLanes sessions={sessions} selectedSession={selectedSession} onSelectSession={onSelectSession} />
      <dl className="run-overview">
        {overviewItems.map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>
              {label === "Status" ? <span className={`status-badge ${String(value).toLowerCase()}`}>{value}</span> : value}
            </dd>
          </div>
        ))}
      </dl>
      <div className="trace-rail">
        {events.map((event, index) => (
          <button
            key={eventKey(event, index)}
            type="button"
            className={`trace-segment ${traceClass(event)} ${event === selectedEvent ? "active" : ""}`}
            title={`${traceLabel(event.source)} / ${event.type}`}
            onClick={() => onSelectEvent(event, index)}
          >
            <span>{formatTraceTime(event.timestamp) || index + 1}</span>
          </button>
        ))}
      </div>
      <div className="trace-events">
        {traceRows.length ? (
          traceRows.map((row) => {
            const key = eventKey(row.event, row.index);
            const title = spanRowTitle(row.event);
            const timing = spanTimingByKey.get(key) || defaultSpanTiming(row.event);
            return (
              <div
                key={key}
                role="button"
                tabIndex={0}
                data-trace-depth={row.depth}
                aria-label={`${title}, ${formatSpanDuration(timing.durationMs)}`}
                className={`trace-row ${traceClass(row.event)} ${row.event === selectedEvent ? "active" : ""} ${row.depth ? "nested" : ""} ${row.hasChildren ? "has-children" : ""}`}
                style={{ "--trace-depth": row.depth } as CSSProperties}
                title={row.event.message || title}
                onClick={() => onSelectEvent(row.event, row.index)}
                onKeyDown={(event) => {
                  if (event.target !== event.currentTarget) return;
                  if (event.key === "Enter" || event.key === " ") {
                    event.preventDefault();
                    onSelectEvent(row.event, row.index);
                  }
                }}
              >
                <strong className="trace-span-name">
                  <span className="trace-tree-prefix">
                    {row.hasChildren ? (
                      <button
                        type="button"
                        className={`trace-row-toggle ${row.collapsed ? "collapsed" : ""}`}
                        aria-label={`${row.collapsed ? "Expand" : "Collapse"} ${title}`}
                        aria-expanded={!row.collapsed}
                        onClick={(event) => {
                          event.preventDefault();
                          event.stopPropagation();
                          toggleTraceNode(row.nodeId);
                        }}
                      >
                        <ChevronRight aria-hidden="true" size={13} strokeWidth={2.2} />
                      </button>
                    ) : (
                      <span className="trace-row-toggle-spacer" aria-hidden="true" />
                    )}
                    <span className="trace-dot" aria-hidden="true" />
                  </span>
                  <span className="trace-title-text">{title}</span>
                </strong>
                <span className="trace-span-duration">{formatSpanDuration(timing.durationMs)}</span>
                <span className="trace-span-track" aria-hidden="true">
                  <span
                    className="trace-span-fill"
                    style={{
                      left: `${timing.left}%`,
                      width: `${timing.width}%`,
                    }}
                  />
                </span>
              </div>
            );
          })
        ) : (
          <div className="run-empty" role={error ? "alert" : "status"}>
            {error ? error
              : loading ? "Loading events…"
              : errorsOnly && !selectedSession ? "No runs with errors."
              : hasRunLink && !selectedSession ? "Trace unavailable. Choose another run."
              : !selectedSession ? "No runs recorded yet."
              : "No events recorded for this run."}
          </div>
        )}
      </div>
    </section>
  );
}

function SessionSelect({ sessions, selectedSession, onSelectSession }: SessionPickerProps) {
  return (
    <select aria-label="Run" disabled={!sessions.length} value={selectedSession?.id || ""} onChange={(event) => onSelectSession(event.target.value)}>
      {!selectedSession && sessions.length > 0 && <option value="" disabled>Choose a run</option>}
      {sessions.length ? (
        sessions.map((session) => (
          <option key={session.id} value={session.id}>
            {sessionTitle(session)} · {session.status}
          </option>
        ))
      ) : (
        <option value="">No runs</option>
      )}
    </select>
  );
}

function SessionLanes({ sessions, selectedSession, onSelectSession }: SessionPickerProps) {
  return (
    <div className="session-lanes">
      {sessions.map((session) => (
        <button key={session.id} type="button" className={`session-lane ${session.id === selectedSession?.id ? "active" : ""}`} onClick={() => onSelectSession(session.id)}>
          <span>{session.deployment_name || session.deployment_id}</span>
          <strong>Run ID {runId(session)}</strong>
          <em>{session.project_name || session.project_id}</em>
          <small className={session.error_count ? "has-errors" : ""}>{session.status} · {runCounts(session)}</small>
        </button>
      ))}
    </div>
  );
}

function runCounts(session: SessionInfo) {
  const events = `${session.event_count} events`;
  if (!session.error_count) return events;
  // Errors come first because narrow run cards cut off the end of this line.
  return `${errorLabel(session.error_count)} · ${events}`;
}

function sessionTitle(session: SessionInfo) {
  return `${session.deployment_name || session.project_name || session.deployment_id} / Run ID ${runId(session)}`;
}

function openExternalUrl(event: MouseEvent, url: string) {
  event.preventDefault();
  event.stopPropagation();
  window.open(url, "_blank", "noopener,noreferrer");
}
