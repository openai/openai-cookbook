import { useRef, useState, type CSSProperties, type PointerEvent, type WheelEvent } from "react";
import type { SessionInfo } from "../api.ts";
import type { AgentRow } from "../deployments.ts";
import { traceRangeOptions, type RangeHours } from "../navigation.ts";
import { buildTraceTimeline, runMarkerTop } from "../runActivity.ts";
import { errorLabel, runId } from "../runList.ts";

export function RecentRunsSummary({ appRows = [], sessions, rangeHours = 24, onRangeChange, onOpenRun }: {
  appRows?: AgentRow[];
  sessions: SessionInfo[];
  rangeHours?: RangeHours;
  onRangeChange: (hours: RangeHours) => void;
  onOpenRun: (session: SessionInfo) => void;
}) {
  const [timelineZoom, setTimelineZoom] = useState(1);
  const gridRef = useRef<HTMLDivElement | null>(null);
  const dragRef = useRef<{
    pointerId: number;
    x: number;
    y: number;
    left: number;
    top: number;
  } | null>(null);
  const activeRange = traceRangeOptions.find((option) => option.hours === rangeHours) || traceRangeOptions.at(-1)!;
  const timeline = buildTraceTimeline(sessions, rangeHours, appRows);
  const tracedCount = timeline.sessions.filter((item) => item.session.trace_id).length;
  const emptyLabel = activeRange.hours === "all" ? "all time" : activeRange.label.toLowerCase();
  const emptyMessage = appRows.length ? `No runs recorded in ${emptyLabel}.` : "Deploy an app to see run activity.";
  const timelineWidth = `${Math.round(1600 * timelineZoom)}px`;

  function resetTimelineView() {
    const grid = gridRef.current;
    dragRef.current = null;
    setTimelineZoom(1);
    if (!grid) return;
    grid.classList.remove("dragging");
    grid.scrollLeft = 0;
    grid.scrollTop = 0;
    window.requestAnimationFrame(() => {
      grid.scrollLeft = 0;
      grid.scrollTop = 0;
    });
  }

  function selectRange(hours: RangeHours) {
    resetTimelineView();
    onRangeChange?.(hours);
  }

  function handleTimelineWheel(event: WheelEvent<HTMLDivElement>) {
    const grid = gridRef.current;
    if (!grid || !timeline.lanes.length) return;
    const delta = Math.abs(event.deltaX) > Math.abs(event.deltaY) ? event.deltaX : event.deltaY;
    if (!delta) return;
    event.preventDefault();
    const rect = grid.getBoundingClientRect();
    const pointerX = event.clientX - rect.left;
    const anchor = (grid.scrollLeft + pointerX) / Math.max(1, grid.scrollWidth);
    setTimelineZoom((zoom) => {
      const scale = delta < 0 ? 1.15 : 1 / 1.15;
      const nextZoom = Math.max(1, Math.min(8, Math.round(zoom * scale * 100) / 100));
      if (nextZoom === zoom) return zoom;
      window.requestAnimationFrame(() => {
        const maxScroll = Math.max(0, grid.scrollWidth - grid.clientWidth);
        grid.scrollLeft = Math.max(0, Math.min(maxScroll, anchor * grid.scrollWidth - pointerX));
      });
      return nextZoom;
    });
  }

  function handleTimelinePointerDown(event: PointerEvent<HTMLDivElement>) {
    const grid = gridRef.current;
    if (!grid || event.button !== 0 || (event.target instanceof Element && event.target.closest("button,a"))) return;
    if (grid.scrollWidth <= grid.clientWidth && grid.scrollHeight <= grid.clientHeight) return;
    dragRef.current = {
      pointerId: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      left: grid.scrollLeft,
      top: grid.scrollTop,
    };
    grid.setPointerCapture?.(event.pointerId);
    grid.classList.add("dragging");
  }

  function handleTimelinePointerMove(event: PointerEvent<HTMLDivElement>) {
    const drag = dragRef.current;
    const grid = gridRef.current;
    if (!drag || !grid || drag.pointerId !== event.pointerId) return;
    grid.scrollLeft = drag.left - (event.clientX - drag.x);
    grid.scrollTop = drag.top - (event.clientY - drag.y);
  }

  function endTimelineDrag(event: PointerEvent<HTMLDivElement>) {
    const drag = dragRef.current;
    const grid = gridRef.current;
    if (!drag || !grid || drag.pointerId !== event.pointerId) return;
    grid.releasePointerCapture?.(event.pointerId);
    grid.classList.remove("dragging");
    dragRef.current = null;
  }

  return (
    <section className="trace-summary primary-section">
      <div className="panel-head">
        <div>
          <p className="eyebrow">Recent runs</p>
          <h3>Run activity</h3>
        </div>
        <div className="trace-summary-controls">
          <span className="panel-count">{tracedCount} traced</span>
          <div className="range-control" aria-label="Run time range">
            {traceRangeOptions.map((option) => (
              <button
                key={option.hours}
                type="button"
                className={option.hours === rangeHours ? "active" : ""}
                onClick={() => selectRange(option.hours)}
              >
                {option.label}
              </button>
            ))}
          </div>
        </div>
      </div>
      <div
        ref={gridRef}
        className={`trace-time-grid ${timeline.lanes.length ? "" : "empty"}`}
        tabIndex={0}
        aria-label="Zoomable run activity timeline"
        style={{ "--trace-time-width": timelineWidth } as CSSProperties}
        onWheel={handleTimelineWheel}
        onPointerDown={handleTimelinePointerDown}
        onPointerMove={handleTimelinePointerMove}
        onPointerUp={endTimelineDrag}
        onPointerCancel={endTimelineDrag}
      >
        {timeline.lanes.length ? (
          <>
            <div className="trace-time-head">
              <span>App</span>
              <div>
                {timeline.ticks.map((tick) => (
                  <span key={tick.key} style={{ left: `${tick.position}%` }}>
                    {tick.label}
                  </span>
                ))}
              </div>
            </div>
            {timeline.lanes.map((lane) => (
              <div key={lane.key} className={`trace-time-row ${lane.hasTrace ? "has-trace" : ""}`}>
                <span className="trace-time-label">
                  <strong>{lane.appName}</strong>
                  <em>{lane.runs.length ? `${lane.runs.length} run${lane.runs.length === 1 ? "" : "s"}` : "No runs in range"}</em>
                </span>
                <div className="trace-time-track">
                  {timeline.ticks.map((tick) => (
                    <i key={`${lane.key}-${tick.key}`} style={{ left: `${tick.position}%` }} />
                  ))}
                  {lane.runs.map((item, index) => (
                    <button
                      key={item.session.id}
                      type="button"
                      className={`${item.session.trace_id ? "trace-time-run trace-platform" : "trace-time-run trace-session"} ${item.position > 82 ? "edge-end" : item.position < 18 ? "edge-start" : ""}`}
                      style={{ left: `${item.position}%`, top: `${runMarkerTop(index, lane.runs.length)}%` }}
                      onClick={() => onOpenRun(item.session)}
                    >
                      <span aria-hidden="true" />
                      <strong>{item.timeLabel}</strong>
                      <em>Run ID {runId(item.session)} · {item.session.event_count} events</em>
                      {item.session.error_count > 0 && (
                        <b className="trace-run-errors">{errorLabel(item.session.error_count)}</b>
                      )}
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </>
        ) : (
          <div className="trace-summary-empty">{emptyMessage}</div>
        )}
      </div>
    </section>
  );
}
