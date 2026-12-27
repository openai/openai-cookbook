import { useEffect, useState, type CSSProperties, type ReactNode } from "react";
import { Activity, Boxes, FileText, Monitor, Moon, PanelLeftClose, PanelLeftOpen, Rocket, Sun } from "lucide-react";
import { views, type View } from "../navigation.ts";
import openaiLogo from "../openai-logomark.svg";

const viewIcons = {
  apps: Rocket,
  traces: Activity,
  logs: FileText,
  system: Boxes,
};

const sidebarCollapsedStorageKey = "deployment-manager.sidebar-collapsed";
const themePreferenceStorageKey = "deployment-manager.theme-preference";
const themePreferences = ["auto", "dark", "light"] as const;
type ThemePreference = typeof themePreferences[number];

export function AppShell({ currentView, pageMeta, loading, error, managerOnline, onNavigate, workspaceStyle, children }: {
  currentView: View;
  pageMeta: string;
  loading: boolean;
  error: string;
  managerOnline: boolean;
  onNavigate: (view: View) => void;
  workspaceStyle?: CSSProperties;
  children: ReactNode;
}) {
  const [sidebarCollapsed, setSidebarCollapsed] = useState(initialSidebarCollapsed);

  useEffect(() => {
    document.body.dataset.sidebar = sidebarCollapsed ? "collapsed" : "expanded";
    try {
      window.localStorage.setItem(sidebarCollapsedStorageKey, String(sidebarCollapsed));
    } catch {
      // Non-critical browser storage can fail in restricted contexts.
    }
  }, [sidebarCollapsed]);

  return (
    <div className={`shell ${sidebarCollapsed ? "sidebar-collapsed" : ""}`}>
      <aside className="sidebar">
        <div className="brand">
          <div className="brand-mark">
            <img src={openaiLogo} alt="" />
            <h1>
              Agents Deployment <span>Manager</span>
            </h1>
          </div>
          <button
            type="button"
            className="sidebar-toggle"
            aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!sidebarCollapsed}
            title={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            onClick={() => setSidebarCollapsed((collapsed) => !collapsed)}
          >
            {sidebarCollapsed ? (
              <PanelLeftOpen aria-hidden="true" size={21} strokeWidth={1.8} />
            ) : (
              <PanelLeftClose aria-hidden="true" size={21} strokeWidth={1.8} />
            )}
          </button>
        </div>
        <nav aria-label="Agent app manager views">
          {views.map((view) => (
            <NavItem key={view} view={view} active={view === currentView} onClick={() => onNavigate(view)} />
          ))}
        </nav>
        <div className="sidebar-footer" title={managerOnline ? "Manager online" : "Manager offline"}>
          <span className={`dot ${managerOnline ? "ok" : ""}`} />
          <span>{managerOnline ? "Manager online" : "Manager offline"}</span>
        </div>
      </aside>

      <main className="workspace" style={workspaceStyle}>
        <header className="topbar">
          <div>
            <h2>{viewLabel(currentView)}</h2>
            {error ? (
              <p className="manager-error" role="alert">{error}</p>
            ) : (
              <p className="crumb" role="status">{loading ? "Loading apps and runs…" : pageMeta}</p>
            )}
          </div>
          <div className="actions">
            <ThemeToggle />
          </div>
        </header>
        {!loading && children}
      </main>
    </div>
  );
}

function NavItem({ view, active, onClick }: { view: View; active: boolean; onClick: () => void }) {
  const Icon = viewIcons[view] || FileText;
  return (
    <button
      type="button"
      className={`nav-item ${active ? "active" : ""}`}
      aria-current={active ? "page" : undefined}
      title={viewLabel(view)}
      onClick={onClick}
    >
      <Icon aria-hidden="true" size={20} strokeWidth={1.7} />
      <span>{viewLabel(view)}</span>
    </button>
  );
}

function viewLabel(view: View) {
  const labels = {
    apps: "Apps",
    traces: "Traces",
    logs: "Logs",
    system: "System",
  };
  return labels[view];
}

function ThemeToggle() {
  const [themePreference, setThemePreference] = useState(initialThemePreference);
  const [resolvedTheme, setResolvedTheme] = useState(() => resolveTheme(themePreference));

  useEffect(() => {
    const media = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
    const applyTheme = () => {
      const nextTheme = themePreference === "auto" ? (media?.matches ? "dark" : "light") : themePreference;
      setResolvedTheme(nextTheme);
      document.documentElement.dataset.theme = nextTheme;
      document.documentElement.dataset.themePreference = themePreference;
      document.documentElement.style.colorScheme = nextTheme;
      document.body.dataset.theme = nextTheme;
      document.body.dataset.themePreference = themePreference;
    };
    applyTheme();
    try {
      window.localStorage.setItem(themePreferenceStorageKey, themePreference);
    } catch {
      // Non-critical browser storage can fail in restricted contexts.
    }
    if (themePreference !== "auto" || !media) return undefined;
    media.addEventListener?.("change", applyTheme);
    media.addListener?.(applyTheme);
    return () => {
      media.removeEventListener?.("change", applyTheme);
      media.removeListener?.(applyTheme);
    };
  }, [themePreference]);

  function onToggle() {
    setThemePreference(nextThemePreference);
  }

  const Icon = themePreference === "auto" ? Monitor : resolvedTheme === "dark" ? Moon : Sun;
  const visibleLabel = themePreference === "auto" ? "Auto" : themePreference === "dark" ? "Dark" : "Light";
  const label = themePreference === "auto" ? `Auto theme (${resolvedTheme})` : `${visibleLabel} theme`;
  return (
    <button type="button" className="theme-toggle" title={label} aria-label={`${label}. Click to change theme.`} onClick={onToggle}>
      <Icon aria-hidden="true" size={18} strokeWidth={1.8} />
      <span>{visibleLabel}</span>
    </button>
  );
}

function initialSidebarCollapsed() {
  try {
    return window.localStorage.getItem(sidebarCollapsedStorageKey) === "true";
  } catch {
    return false;
  }
}

function initialThemePreference(): ThemePreference {
  try {
    const stored = window.localStorage.getItem(themePreferenceStorageKey);
    return themePreferences.find((item) => item === stored) ?? "auto";
  } catch {
    return "auto";
  }
}

function systemTheme(): "dark" | "light" {
  if (typeof window === "undefined" || !window.matchMedia) return "light";
  return window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

function resolveTheme(preference: ThemePreference) {
  return preference === "auto" ? systemTheme() : preference;
}

function nextThemePreference(preference: ThemePreference) {
  const currentIndex = themePreferences.indexOf(preference);
  return themePreferences[(currentIndex + 1) % themePreferences.length] || "auto";
}
