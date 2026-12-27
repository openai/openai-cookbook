import type { SessionInfo } from "./api.ts";
import type { AgentRow } from "./deployments.ts";
import type { RangeHours } from "./navigation.ts";

interface TimelineLane {
  key: string;
  appName: string;
  runs: Array<{ session: SessionInfo; date: Date; timeLabel: string; position: number }>;
  hasTrace: boolean;
}

export function buildTraceTimeline(sessions: SessionInfo[], rangeHours: RangeHours = 24, appRows: AgentRow[] = []) {
  const now = Date.now();
  const appOrder = new Map(appRows.map((row, index) => [row.id, index]));
  const lanes = buildAppTimelineLanes(appRows);
  const lanesByKey = new Map(lanes.map((lane) => [lane.key, lane]));
  const datedSessions = sessions
    .map((session) => {
      const date = parseSessionDate(session);
      return date ? { session, date } : null;
    })
    .filter((item) => item !== null);
  const allTime = rangeHours === "all";
  const max = allTime && datedSessions.length ? Math.max(...datedSessions.map((item) => item.date.getTime()), now) : now;
  const min = allTime
    ? datedSessions.length
      ? Math.min(...datedSessions.map((item) => item.date.getTime()), now)
      : now - 24 * 60 * 60 * 1000
    : now - rangeHours * 60 * 60 * 1000;
  const range = Math.max(1, max - min);
  const items = datedSessions
    .filter((item) => allTime || (item.date.getTime() >= min && item.date.getTime() <= max))
    .sort((a, b) => {
      const appDelta = (appOrder.get(a.session.deployment_id) ?? appRows.length)
        - (appOrder.get(b.session.deployment_id) ?? appRows.length);
      if (appDelta) return appDelta;
      return b.date.getTime() - a.date.getTime();
    })
    .map((item) => ({
      ...item,
      appName: item.session.deployment_name || item.session.project_name || item.session.deployment_id,
      dateLabel: formatTraceDate(item.date),
      timeLabel: formatGridTime(item.date),
      position: Math.max(0, Math.min(100, ((item.date.getTime() - min) / range) * 100)),
    }));

  const ticks = Array.from({ length: 7 }, (_, index) => {
    const position = (index / 6) * 100;
    const date = new Date(min + (range * position) / 100);
    return {
      key: `${index}-${date.getTime()}`,
      label: formatGridTime(date),
      position,
    };
  });

  for (const item of items) {
    const laneKey = item.session.deployment_id;
    let lane = lanesByKey.get(laneKey);
    if (!lane) {
      lane = { key: laneKey, appName: item.appName, runs: [], hasTrace: false };
      lanes.push(lane);
      lanesByKey.set(laneKey, lane);
    }
    lane.runs.push(item);
    lane.hasTrace = lane.hasTrace || Boolean(item.session.trace_id);
  }

  return {
    ticks,
    sessions: items,
    lanes: lanes
      .map((lane) => ({
        ...lane,
        runs: lane.runs.sort((a, b) => b.date.getTime() - a.date.getTime()),
      }))
      .filter((lane) => appRows.length || lane.runs.length),
  };
}

function buildAppTimelineLanes(appRows: AgentRow[]): TimelineLane[] {
  return appRows.map((row) => ({
    key: row.id,
    appName: row.name,
    runs: [],
    hasTrace: false,
  }));
}

export function runMarkerTop(index: number, total: number) {
  if (total <= 1) return 50;
  const visibleIndex = index % 3;
  if (visibleIndex === 0) return 50;
  return visibleIndex === 1 ? 28 : 72;
}

function parseSessionDate(session: SessionInfo) {
  const timestamp = session?.updated_at || session?.started_at;
  if (!timestamp) return null;
  const date = new Date(timestamp);
  return Number.isNaN(date.getTime()) ? null : date;
}

function formatTraceDate(date: Date) {
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
  }).format(date);
}

function formatGridTime(date: Date) {
  return new Intl.DateTimeFormat(undefined, {
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}
