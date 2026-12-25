type Flight = {
  flightNumber: string;
  origin: string;
  destination: string;
  travelDate: string;
  status?: string;
  summary?: string;
  departTime?: string;
  arriveTime?: string;
  fareUsd?: number;
};
type FlightResult = {
  action: string;
  summary?: string;
  flights?: Flight[];
  flight?: Flight;
};

const messageEl = document.querySelector("#message");
const cardsEl = document.querySelector("#cards");

const addText = (parent: HTMLElement, className: string, value: unknown) => {
  const element = document.createElement("span");
  element.className = className;
  element.textContent = String(value ?? "");
  parent.appendChild(element);
};

const renderFlight = (flight: Flight, statusMode: boolean) => {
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
  if (statusMode) {
    addText(details, "status", `Status: ${flight.status || "unknown"}`);
    addText(details, "summary", flight.summary);
  } else {
    addText(details, "time", `${flight.departTime}–${flight.arriveTime}`);
    addText(details, "fare", `$${flight.fareUsd}`);
  }
  card.appendChild(details);
  cardsEl.appendChild(card);
};

const render = (payload: FlightResult) => {
  cardsEl.replaceChildren();
  messageEl.classList.remove("error");
  if (!payload || typeof payload !== "object") {
    messageEl.textContent = "No flight result was returned.";
    return;
  }
  if (payload.action === "search_flights" && Array.isArray(payload.flights)) {
    messageEl.textContent = payload.summary || `${payload.flights.length} options found.`;
    payload.flights.forEach((flight) => renderFlight(flight, false));
    return;
  }
  if ((payload.action === "get_upcoming_status" || payload.action === "get_live_status") && payload.flight) {
    messageEl.textContent = payload.flight.summary || "Flight status ready.";
    renderFlight(payload.flight, true);
    return;
  }
  messageEl.textContent = "The flight result did not match the expected schema.";
  messageEl.classList.add("error");
};

let rpcId = 0;
const pending = new Map<number, { resolve(value: unknown): void; reject(error: unknown): void }>();
const request = (method: string, params: object) => new Promise((resolve, reject) => {
  const id = ++rpcId;
  pending.set(id, { resolve, reject });
  window.parent.postMessage({ jsonrpc: "2.0", id, method, params }, "*");
});
const notify = (method: string, params: object) => {
  window.parent.postMessage({ jsonrpc: "2.0", method, params }, "*");
};

window.addEventListener("message", (event) => {
  if (event.source !== window.parent) return;
  const packet = event.data;
  if (!packet || packet.jsonrpc !== "2.0") return;
  if (typeof packet.id === "number") {
    const waiter = pending.get(packet.id);
    if (!waiter) return;
    pending.delete(packet.id);
    packet.error ? waiter.reject(packet.error) : waiter.resolve(packet.result);
    return;
  }
  if (packet.method === "ui/notifications/tool-result") {
    render(packet.params?.structuredContent);
  }
}, { passive: true });

try {
  await request("ui/initialize", {
    appInfo: { name: "flight-status-widget", version: "1.0.0" },
    appCapabilities: {},
    protocolVersion: "2026-01-26"
  });
  notify("ui/notifications/initialized", {});
} catch (error) {
  messageEl.textContent = "Unable to initialize the widget bridge.";
  messageEl.classList.add("error");
  console.error(error);
}

const { openai } = window as Window & { openai?: { toolOutput?: FlightResult } };
if (openai?.toolOutput) render(openai.toolOutput);
