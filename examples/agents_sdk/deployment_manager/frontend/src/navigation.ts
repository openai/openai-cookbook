import type { RunLink } from "./runList.ts";

export const views = ["apps", "traces", "logs", "system"] as const;
export type View = typeof views[number];

const appTabs = ["overview", "runs", "logs", "system"] as const;
export type AppDetailTab = typeof appTabs[number];
export type AppTab = AppDetailTab | "list";

export const traceRangeOptions = [
  { hours: "all", label: "All", param: "all" },
  { hours: 168, label: "7d", param: "7d" },
  { hours: 24, label: "1d", param: "1d" },
] as const;
export type RangeHours = typeof traceRangeOptions[number]["hours"];

interface UrlPatch extends RunLink {
  view?: View;
  appId?: string | null;
  appTab?: AppTab | null;
  rangeHours?: RangeHours;
}

function normalizeView(view: string) {
  return views.find((item) => item === view) ?? "apps";
}

function normalizeAppTab(tab: string) {
  if (tab === "traces" || tab === "runs") return "runs";
  return appTabs.find((item) => item === tab) ?? "list";
}

function tabUrlValue(tab: AppTab) {
  return tab === "runs" ? "traces" : tab;
}

function rangeHoursFromParam(value: string) {
  const option = traceRangeOptions.find((item) => item.param === value);
  return option?.hours || 24;
}

function rangeParamFromHours(hours: RangeHours) {
  const option = traceRangeOptions.find((item) => item.hours === hours);
  return option?.param || "1d";
}

export function readUrlState(url = new URL(window.location.href)) {
  const hasRunLink = url.searchParams.get("trace_id") || url.searchParams.get("session_id");
  const view: View = !url.hash && hasRunLink ? "traces" : normalizeView(url.hash.replace("#", ""));
  const appId = url.searchParams.get("app_id") || "";
  const appTab: AppTab = view === "apps" ? normalizeAppTab(url.searchParams.get("tab") || (appId ? "overview" : "")) : "list";
  return {
    view,
    appTab,
    appId,
    traceId: url.searchParams.get("trace_id") || "",
    sessionId: url.searchParams.get("session_id") || "",
    eventId: url.searchParams.get("event_id") || "",
    rangeHours: rangeHoursFromParam(url.searchParams.get("range") || "1d"),
  };
}

export function urlWithPatch(current: URL, patch: UrlPatch) {
  const url = new URL(current);
  if (patch.view) {
    url.hash = `#${normalizeView(patch.view)}`;
  }
  const paramPatch = {
    app_id: patch.appId,
    tab: patch.appTab ? tabUrlValue(patch.appTab) : patch.appTab,
    trace_id: patch.traceId,
    session_id: patch.sessionId,
    event_id: patch.eventId,
    range: patch.rangeHours !== undefined ? rangeParamFromHours(patch.rangeHours) : undefined,
  };
  for (const [key, value] of Object.entries(paramPatch)) {
    if (value === undefined) continue;
    if (value === null || value === "" || (key === "tab" && value === "list")) {
      url.searchParams.delete(key);
    } else {
      url.searchParams.set(key, String(value));
    }
  }
  return url;
}

export function writeUrlState(patch: UrlPatch, { replace = false } = {}) {
  const current = new URL(window.location.href);
  const next = urlWithPatch(current, patch);
  if (next.href !== current.href) {
    window.history[replace ? "replaceState" : "pushState"](null, "", next);
  }
}
