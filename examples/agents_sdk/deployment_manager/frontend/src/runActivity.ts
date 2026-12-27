import type { SessionInfo } from "./api.ts";
import type { AgentRow } from "./deployments.ts";
import type { RangeHours } from "./navigation.ts";

interface TimelineLane {
  key: string;
  appName: string;
  runs: Array<{ session: SessionInfo; date: Date; timeLabel: string; position: number }>;
  hasTrace: boolean;
  matchKeys: string[];
}

export function buildTraceTimeline(sessions: SessionInfo[], rangeHours: RangeHours = 24, appRows: AgentRow[] = []) {
  const now = Date.now();
  const appOrder = buildAppOrder(appRows);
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
      const appDelta = sessionAppOrder(a.session, appOrder) - sessionAppOrder(b.session, appOrder);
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
    let laneKey = sessionAppLaneKey(item.session, lanes);
    if (!laneKey) {
      laneKey = `session-${item.session.deployment_id || item.session.project_id || item.appName}`;
      if (!lanesByKey.has(laneKey)) {
        const lane = {
          key: laneKey,
          appName: item.appName,
          runs: [],
          hasTrace: false,
          matchKeys: [],
        };
        lanes.push(lane);
        lanesByKey.set(laneKey, lane);
      }
    }
    const lane = lanesByKey.get(laneKey)!;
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

function appMatchKeys(row: AgentRow) {
  return [
    row.id,
    row.name,
    row.deployment?.id,
    row.deployment?.name,
    row.project?.id,
    row.project?.name,
  ].filter((key): key is string => Boolean(key));
}

function buildAppTimelineLanes(appRows: AgentRow[]): TimelineLane[] {
  return appRows.map((row, index) => {
    const key = row.id || row.deployment?.id || row.project?.id || `app-${index}`;
    return {
      key,
      appName: row.name || row.deployment?.name || row.project?.name || key,
      runs: [],
      hasTrace: false,
      matchKeys: appMatchKeys(row),
    };
  });
}

function sessionAppLaneKey(session: SessionInfo, lanes: TimelineLane[]) {
  const sessionKeys = [
    session.deployment_id,
    session.deployment_name,
    session.project_id,
    session.project_name,
  ].filter(Boolean);
  return lanes.find((lane) => lane.matchKeys.some((key) => sessionKeys.includes(key)))?.key || "";
}

export function runMarkerTop(index: number, total: number) {
  if (total <= 1) return 50;
  const visibleIndex = index % 3;
  if (visibleIndex === 0) return 50;
  return visibleIndex === 1 ? 28 : 72;
}

function buildAppOrder(appRows: AgentRow[]) {
  const order = new Map<string, number>();
  appRows.forEach((row, index) => {
    for (const key of appMatchKeys(row)) {
      if (!order.has(key)) order.set(key, index);
    }
  });
  return order;
}

function sessionAppOrder(session: SessionInfo, appOrder: Map<string, number>) {
  for (const key of [
    session.deployment_id,
    session.deployment_name,
    session.project_id,
    session.project_name,
  ]) {
    const index = key ? appOrder.get(key) : undefined;
    if (index !== undefined) return index;
  }
  return Number.MAX_SAFE_INTEGER;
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
