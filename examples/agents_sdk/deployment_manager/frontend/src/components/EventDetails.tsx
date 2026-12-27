import { useState, type HTMLAttributes } from "react";
import { Check, Copy } from "lucide-react";
import type { TimelineEvent } from "../api.ts";
import type { Detail } from "../deployments.ts";
import { detailPaneMinWidth, detailPaneMaxWidth } from "../hooks/useDetailPane.ts";
import { eventStatus } from "../runList.ts";
import { eventTitle, formatTraceTime, traceLabel } from "../trace.ts";
import { MarkdownView } from "./MarkdownView.tsx";

export function EventDetailPane({ event, resizeHandleProps = null }: {
  event: TimelineEvent | null;
  resizeHandleProps?: HTMLAttributes<HTMLDivElement> | null;
}) {
  return (
    <aside className="pane detail-pane event-detail-pane">
      {resizeHandleProps && (
        <div
          className="detail-resizer"
          role="separator"
          aria-label="Resize details pane"
          aria-orientation="vertical"
          aria-valuemin={detailPaneMinWidth}
          aria-valuemax={detailPaneMaxWidth}
          tabIndex={0}
          {...resizeHandleProps}
        />
      )}
      <div className="panel-head">
        <div>
          <p className="eyebrow">Details</p>
          <h3>{event ? eventTitle(event) : "Select an event"}</h3>
        </div>
      </div>
      {event ? (
        <EventDetailContent event={event} />
      ) : (
        <div className="detail-empty">Select an event to inspect its payload.</div>
      )}
    </aside>
  );
}

function isTimelineEvent(value: unknown): value is Partial<TimelineEvent> {
  return Boolean(value && typeof value === "object" && ("source" in value || "type" in value || "timestamp" in value));
}

export function DetailContent({ detail }: { detail: Detail }) {
  if (detail.format === "json") {
    const parsed = parseJson(detail.text);
    if (isTimelineEvent(parsed)) {
      return <EventDetailContent event={parsed} />;
    }
    return <JsonView text={detail.text} />;
  }
  if (detail.format === "markdown") {
    return <MarkdownView className="markdown-body detail-content" text={detail.text} />;
  }
  return <pre className="logs">{detail.text}</pre>;
}

function EventDetailContent({ event }: { event: Partial<TimelineEvent> }) {
  const [copied, setCopied] = useState(false);
  const stats = [
    ["Source", traceLabel(event.source)],
    ["Type", event.type || "-"],
    ["Time", formatTraceTime(event.timestamp) || "-"],
    ["Status", eventStatus(event)],
  ];
  const summary = event.message || event.summary || event.error || "No summary recorded for this event.";
  const rawEventJson = JSON.stringify(event, null, 2);

  async function copyRawEvent() {
    const didCopy = await writeClipboardText(rawEventJson);
    if (!didCopy) return;
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1200);
  }

  return (
    <div className="event-detail-content">
      <div className="event-detail-stats">
        {stats.map(([label, value]) => (
          <div key={label}>
            <span>{label}</span>
            {label === "Status" ? <strong className={`status-badge ${value.toLowerCase()}`}>{value}</strong> : <strong>{value}</strong>}
          </div>
        ))}
      </div>
      <section className="event-detail-summary">
        <span>Summary</span>
        <p>{summary}</p>
      </section>
      <section className="event-detail-accordion">
        <header>
          <span>Raw event</span>
          <button type="button" className="copy-button" onClick={copyRawEvent} aria-label="Copy raw event JSON">
            {copied ? <Check aria-hidden="true" size={14} strokeWidth={2} /> : <Copy aria-hidden="true" size={14} strokeWidth={2} />}
            <span>{copied ? "Copied" : "Copy"}</span>
          </button>
        </header>
        <div className="json-view" role="region" aria-label="Raw event JSON">
          <JsonNode value={event} />
        </div>
      </section>
    </div>
  );
}

function JsonView({ text }: { text: string }) {
  const parsed = parseJson(text);
  if (parsed === null) {
    return <pre className="logs">{text}</pre>;
  }
  return (
    <div className="json-view" role="region" aria-label="JSON detail">
      <JsonNode value={parsed} />
    </div>
  );
}

function JsonNode({ value }: { value: unknown }) {
  if (Array.isArray(value)) {
    if (!value.length) return <span className="json-token muted">[]</span>;
    return (
      <span className="json-node">
        <span className="json-token punctuation">[</span>
        <span className="json-children">
          {value.map((item, index) => (
            <span key={index} className="json-row">
              <JsonNode value={item} />
              {index < value.length - 1 && <span className="json-token punctuation">,</span>}
            </span>
          ))}
        </span>
        <span className="json-token punctuation">]</span>
      </span>
    );
  }

  if (value && typeof value === "object") {
    const entries = Object.entries(value);
    if (!entries.length) return <span className="json-token muted">{"{}"}</span>;
    return (
      <span className="json-node">
        <span className="json-token punctuation">{"{"}</span>
        <span className="json-children">
          {entries.map(([key, item], index) => (
            <span key={key} className="json-row">
              <span className="json-key">"{key}"</span>
              <span className="json-token punctuation">: </span>
              <JsonNode value={item} />
              {index < entries.length - 1 && <span className="json-token punctuation">,</span>}
            </span>
          ))}
        </span>
        <span className="json-token punctuation">{"}"}</span>
      </span>
    );
  }

  if (typeof value === "string") return <span className="json-string">"{value}"</span>;
  if (typeof value === "number") return <span className="json-number">{value}</span>;
  if (typeof value === "boolean") return <span className="json-boolean">{String(value)}</span>;
  return <span className="json-token muted">null</span>;
}

async function writeClipboardText(text: string) {
  const textarea = document.createElement("textarea");
  textarea.value = text;
  textarea.setAttribute("readonly", "");
  textarea.style.position = "fixed";
  textarea.style.top = "-1000px";
  document.body.appendChild(textarea);
  textarea.select();
  const copied = document.execCommand("copy");
  textarea.remove();
  if (copied) return true;

  if (navigator.clipboard?.writeText) {
    try {
      await navigator.clipboard.writeText(text);
      return true;
    } catch {
      return false;
    }
  }
  return false;
}

function parseJson(text: string): unknown {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}
