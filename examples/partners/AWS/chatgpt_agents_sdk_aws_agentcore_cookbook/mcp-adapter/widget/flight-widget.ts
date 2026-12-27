import type {
  McpUiInitializedNotification,
  McpUiInitializeRequest,
  McpUiToolResultNotification
} from "@modelcontextprotocol/ext-apps";
import { z } from "zod";

import { FlightSchema, TripStatusSchema } from "../schemas/flight.js";

declare global {
  interface Window {
    openai?: { toolOutput?: unknown };
  }
}

// Validate host data before rendering, keeping the display fallbacks for missing text.
const StatusFlightSchema = TripStatusSchema.extend({
  status: z.string().nullish(),
  summary: z.string().nullish()
});
const WidgetResultSchema = z.discriminatedUnion("action", [
  z.object({
    action: z.literal("search_flights"),
    flights: z.array(FlightSchema),
    summary: z.string().nullish()
  }),
  z.object({
    action: z.enum(["get_upcoming_status", "get_live_status"]),
    flight: StatusFlightSchema
  })
]);

const message = document.getElementById("message")!;
const cards = document.getElementById("cards")!;

function addText(parent: HTMLElement, className: string, value: string) {
  const element = document.createElement("span");
  element.className = className;
  element.textContent = value;
  parent.appendChild(element);
}

function renderFlight(flight: z.infer<typeof FlightSchema> | z.infer<typeof StatusFlightSchema>) {
  const card = document.createElement("article");
  card.className = "card";
  const route = document.createElement("div");
  route.className = "route";
  addText(route, "flight-number", flight.flightNumber);
  addText(route, "airport", flight.origin);
  addText(route, "arrow", "→");
  addText(route, "airport", flight.destination);
  card.appendChild(route);

  const details = document.createElement("div");
  details.className = "details";
  addText(details, "date", flight.travelDate);
  if ("fareUsd" in flight) {
    addText(details, "time", `${flight.departTime}–${flight.arriveTime}`);
    addText(details, "fare", `$${flight.fareUsd}`);
  } else {
    addText(details, "status", `Status: ${flight.status || "unknown"}`);
    addText(details, "summary", flight.summary ?? "");
  }
  card.appendChild(details);
  cards.appendChild(card);
}

function render(payload: unknown) {
  cards.replaceChildren();
  message.classList.remove("error");
  if (!payload || typeof payload !== "object") {
    message.textContent = "No flight result was returned.";
    return;
  }

  const result = WidgetResultSchema.safeParse(payload);
  if (!result.success) {
    message.textContent = "The flight result did not match the expected schema.";
    message.classList.add("error");
    return;
  }
  const data = result.data;
  if (data.action === "search_flights") {
    message.textContent = data.summary || `${data.flights.length} options found.`;
    data.flights.forEach(renderFlight);
  } else {
    message.textContent = data.flight.summary || "Flight status ready.";
    renderFlight(data.flight);
  }
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

const initialize: McpUiInitializeRequest = {
  method: "ui/initialize",
  params: {
    appInfo: { name: "flight-status-widget", version: "1.0.0" },
    appCapabilities: {},
    protocolVersion: "2026-01-26"
  }
};
const initialized: McpUiInitializedNotification = {
  method: "ui/notifications/initialized",
  params: {}
};
const toolResult: McpUiToolResultNotification["method"] = "ui/notifications/tool-result";
const initializeId = 1;
const initialOutput = window.openai?.toolOutput;
let waitingForReply = true;
let receivedToolResult = false;

window.addEventListener("message", (event: MessageEvent<unknown>) => {
  const packet = event.data;
  if (event.source !== window.parent || !isRecord(packet) || packet.jsonrpc !== "2.0") return;

  if (packet.method === toolResult && !("id" in packet)) {
    receivedToolResult = true;
    render(isRecord(packet.params) ? packet.params.structuredContent : undefined);
    return;
  }

  if (!waitingForReply || packet.id !== initializeId || "method" in packet) return;
  const output = window.openai?.toolOutput;
  if (isRecord(packet.error)) {
    if (!receivedToolResult && !initialOutput && !output) {
      message.textContent = "Unable to initialize the widget bridge.";
      message.classList.add("error");
    }
    console.error(packet.error);
  } else if (isRecord(packet.result)) {
    window.parent.postMessage({ jsonrpc: "2.0", ...initialized }, "*");
  } else {
    return;
  }
  waitingForReply = false;
  if (!receivedToolResult && output && output !== initialOutput) render(output);
});

// The host may expose the initial result without answering MCP initialization.
if (initialOutput) render(initialOutput);
window.parent.postMessage({ jsonrpc: "2.0", id: initializeId, ...initialize }, "*");
