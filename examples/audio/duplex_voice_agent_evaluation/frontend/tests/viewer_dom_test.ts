// Dependency-free smoke test for the module embedded in a Python export.
import assert from "node:assert/strict";
import { resolveObjectURL } from "node:buffer";
import { readFileSync } from "node:fs";
import type { ViewerData } from "../src/types.ts";

function readText(file: string | URL) {
  return readFileSync(file, "utf8").replaceAll("\r\n", "\n");
}

const html = readText(process.argv[2]);
const dataTag = '<script id="viewer-data" type="application/json">';
const start = html.indexOf(dataTag);
const end = html.indexOf("</script>", start);
assert.ok(start >= 0 && end > start, "missing exported report data");
const payload: ViewerData = JSON.parse(html.slice(start + dataTag.length, end));
const build = readText(new URL("../../run_harness/visualization/dist/index.html", import.meta.url));
const script = build.match(/<script type="module"[^>]*>([\s\S]+?)<\/script>/);
assert.ok(script && html.includes(script[0]), "missing embedded renderer");

class Element {
  readonly tagName: string;
  children: Element[] = [];
  parentElement?: Element;
  dataset: Record<string, string> = {};
  style: Record<string, string> = {};
  attributes: Record<string, string> = {};
  listeners: Record<string, ((event: object) => void)[]> = {};
  className = "";
  title = "";
  hidden = false;
  scrollTop = 0;
  ownText = "";
  id = "";
  value = "";
  open = false;
  disabled = false;
  scrolled = false;

  constructor(tag: string) {
    this.tagName = tag.toUpperCase();
  }

  classList = {
    toggle: (name: string, enabled?: boolean) => {
      const names = new Set(this.className.split(/\s+/).filter(Boolean));
      if (enabled === undefined) enabled = !names.has(name);
      if (enabled) names.add(name); else names.delete(name);
      this.className = [...names].join(" ");
      return enabled;
    },
    contains: (name: string) => this.className.split(/\s+/).includes(name)
  };
  set textContent(text: string) { this.ownText = String(text); this.children = []; }
  get textContent(): string { return this.ownText + this.children.map(child => child.textContent).join(""); }
  appendChild(child: Element) { this.children.push(child); child.parentElement = this; return child; }
  replaceChildren(...children: Element[]) { this.children = []; children.forEach(child => this.appendChild(child)); }
  setAttribute(name: string, value: string) { this.attributes[name] = String(value); if (name === "class") this.className = value; }
  addEventListener(name: string, callback: (event: object) => void) { (this.listeners[name] ||= []).push(callback); }
  dispatch(name: string) {
    const event = { target: this, preventDefault() {}, stopPropagation() {} };
    for (const callback of this.listeners[name] || []) callback(event);
  }
  matches(selector: string) {
    return selector.split(",").some(part => {
      part = part.trim();
      if (part.startsWith(".")) return this.classList.contains(part.slice(1));
      if (part.startsWith("#")) return this.id === part.slice(1);
      if (part.startsWith("[data-")) {
        const key = part.slice(6, -1).replace(/-([a-z])/g, (_, char: string) => char.toUpperCase());
        return this.dataset[key] !== undefined;
      }
      return this.tagName === part.toUpperCase();
    });
  }
  closest(selector: string): Element | null { return this.matches(selector) ? this : this.parentElement?.closest(selector) || null; }
  querySelectorAll(selector: string): Element[] {
    return this.children.flatMap(child => [...(child.matches(selector) ? [child] : []), ...child.querySelectorAll(selector)]);
  }
  querySelector(selector: string) { return this.querySelectorAll(selector)[0] || null; }
  getBoundingClientRect() { return { left: 0, top: 0, width: 960, height: 30 }; }
  scrollIntoView() { this.scrolled = true; }
  focus() { document.activeElement = this; }
}

class Recording extends Element {
  paused = true;
  currentTime = 0;
  src = "";
  playbackRate = 1;
  pause() { this.paused = true; }
  play() { this.paused = false; return Promise.resolve(); }
  removeAttribute(name: string) {
    assert.equal(name, "src");
    this.src = "";
  }
  load() { this.currentTime = 0; }
}

const root = new Element("body");
const audio = new Recording("audio");
for (const [, tag, id] of html.matchAll(/<(\w+)[^>]*\bid="([^"]+)"/g)) {
  const element = tag === "audio" ? audio : new Element(tag);
  element.id = id;
  root.appendChild(element);
}

function byId(id: string) {
  const found = root.querySelector("#" + id);
  assert.ok(found, "missing element: " + id);
  return found;
}

const document = {
  getElementById: byId,
  createElement: (tag: string) => new Element(tag),
  createElementNS: (_: string, tag: string) => new Element(tag),
  addEventListener() {},
  activeElement: null as Element | null
};

// Add two overlapping, same-name calls to exercise exact marker navigation.
const scenario = payload.scenarios[0];
const audioMetrics = scenario.finalMetrics.audio;
assert.ok(audioMetrics);
audioMetrics.metrics_version = "2.0";
scenario.turns = [{role: "caller", startMs: 0, endMs: 280, text: "</script><img src=x onerror=alert(1)>"},
  {role: "assistant", startMs: 200, endMs: 800, text: "Let me check. Here is the result."}];
scenario.delegations = [{timeMs: 100, target: "client", status: "completed", responseCount: 1,
  responses: ["Done."], toolCount: 2, tools: [{name: "lookup", status: "completed", toolIndex: 0},
    {name: "lookup", status: "failed", toolIndex: 1}]}];
scenario.toolCalls = [{timeMs: 250, name: "lookup", status: "completed", arguments: {date: "first"}, delegationIndex: 0},
  {timeMs: 300, name: "lookup", status: "failed", arguments: {date: "second"}, delegationIndex: 0}];
scenario.eventAnnotations = [{timeMs: 100, kind: "delegation", label: "Delegation · client", delegationIndex: 0},
  {timeMs: 250, kind: "tool", label: "lookup", status: "completed", toolIndex: 0},
  {timeMs: 300, kind: "tool", label: "lookup", status: "failed", toolIndex: 1}];
// Use the real scenario for navigation, then switch to unavailable recordings and back.
const invalid = ["missing.wav", "data:audio/wav;base64,!", "data:audio/wav;base64,AA=="];
for (const audioData of invalid) {
  payload.scenarios.push({ ...scenario, id: "invalid-" + payload.scenarios.length, audioData });
}
// At 90 seconds each 40 ms interval is narrower than a pixel on a typical display.
const shortOverlapIndex = payload.scenarios.length;
payload.scenarios.push({
  ...scenario, id: "short-overlaps", waveform: { ...scenario.waveform, durationMs: 90_000 },
  overlaps: [{ startMs: 60_200, endMs: 60_240 }, { startMs: 60_300, endMs: 60_340 }]
});
const noOverlapIndex = payload.scenarios.length;
payload.scenarios.push({ ...scenario, id: "no-overlap", overlaps: [] });
byId("viewer-data").textContent = JSON.stringify(payload);
Object.assign(globalThis, {
  document, Element,
  window: { matchMedia: () => ({matches: false}), addEventListener() {} },
  requestAnimationFrame: () => 1,
  cancelAnimationFrame() {}
});
// Load the checked local module, never execute arbitrary code from an input report.
await import("data:text/javascript;base64," + Buffer.from(script[1]).toString("base64"));

const transcript = byId("transcript-list");
assert.equal(transcript.querySelectorAll(".backend-row").length, 3);
assert.ok(transcript.querySelectorAll("details").every(item => !item.open), "backend details start collapsed");
assert.equal(transcript.children.length, 2, "the conversation contains speech turns, not interleaved backend events");
const responseGroup = transcript.children[1];
assert.equal(responseGroup.children[0].classList.contains("transcript-row"), true, "speech is displayed first");
assert.deepEqual(responseGroup.querySelectorAll(".backend-row").map(row => row.id),
  ["activity-delegation-0", "activity-tool-0", "activity-tool-1"], "related activity follows the response");
assert.equal(byId("activity-delegation-0").closest(".transcript-row"), null,
  "activity controls are not nested inside the speech seek button");
const markers = byId("events-track").querySelectorAll(".event-marker");
const targets = [
  [0, "activity-delegation-0", .1],
  [1, "activity-tool-0", .25],
  [2, "activity-tool-1", .3]
] as const;
for (const [index, expected, time] of targets) {
  markers[index].dispatch("click");
  const row = byId(expected);
  assert.equal(row.querySelector("details")?.open, true);
  assert.equal(row.scrolled, true);
  assert.equal(document.activeElement, row.querySelector("summary"));
  assert.equal(row.classList.contains("is-selected"), true);
  assert.equal(audio.currentTime, time);
}
assert.match(byId("activity-tool-1").textContent, /second/);
assert.equal(transcript.querySelector(".transcript-text")?.textContent, scenario.turns[0].text);
assert.deepEqual(markers.map(marker => marker.dataset.timeMs), ["100", "250", "300"]);
assert.deepEqual(markers.map(marker => marker.dataset.lane), ["0", "1", "2"]);
assert.equal(byId("caller-track").querySelector(".overlap-region")?.style.left, "50%");
assert.equal(byId("assistant-track").querySelector(".overlap-region")?.style.width, "25%");
assert.equal(byId("overlap-summary").textContent, "1 overlap · 200 ms total");
byId("events-track").querySelector(".latency-span")?.dispatch("click");
assert.equal(audio.currentTime, .2);
assert.equal(transcript.querySelectorAll(".is-active").length, 2, "both speakers are active at 200 ms");
byId("play-button").dispatch("click");
assert.equal(audio.paused, false);
byId("speed-button").dispatch("click");
assert.equal(audio.playbackRate, 1.25);
byId("play-button").dispatch("click");
assert.equal(audio.paused, true);

function checkOverlaps() {
  const select = byId("scenario-select");
  const details = byId("overlap-details");
  const list = byId("overlap-list");
  const msPerPercent = payload.scenarios[shortOverlapIndex].waveform.durationMs / 100;
  select.value = String(shortOverlapIndex);
  select.dispatch("change");
  for (const track of ["caller-track", "assistant-track"]) {
    const regions = byId(track).querySelectorAll(".overlap-region");
    assert.equal(regions.length, 2);
    for (const [index, region] of regions.entries()) {
      const start = Number.parseFloat(region.style.left) * msPerPercent;
      const duration = Number.parseFloat(region.style.width) * msPerPercent;
      assert.ok(region.style.left.endsWith("%") && region.style.width.endsWith("%"));
      assert.ok(Math.abs(start - (60_200 + index * 100)) < 1e-6);
      assert.ok(Math.abs(duration - 40) < 1e-6, "shading must not extend into the pause");
      assert.equal(region.title, "Overlapping speech · 40 ms");
    }
  }
  assert.equal(details.hidden, false);
  assert.equal(details.open, false);
  assert.equal(byId("overlap-summary").textContent, "2 overlaps · 80 ms total");
  details.open = true;
  const buttons = list.querySelectorAll("button");
  assert.deepEqual(buttons.map(button => button.textContent),
    ["1:00.200–1:00.240 · 40 ms", "1:00.300–1:00.340 · 40 ms"]);
  assert.equal(buttons[1].attributes["aria-label"], "Seek to overlap " + buttons[1].textContent);
  buttons[1].dispatch("click");
  assert.equal(audio.currentTime, 60.3);
  list.scrollTop = 72;
  select.value = String(noOverlapIndex);
  select.dispatch("change");
  assert.equal(list.scrollTop, 0);
  assert.equal(details.hidden, true);
  assert.equal(details.open, false);
  assert.equal(list.children.length, 0);
  assert.equal(byId("caller-track").querySelector(".overlap-region"), null);
  select.value = "0";
  select.dispatch("change");
  assert.equal(details.hidden, false);
  assert.equal(list.children.length, 1);
}

checkOverlaps();

const renderedPaths = new Set(byId("metric-list").querySelectorAll(".metric-row").map(row => row.dataset.metricPath));
function checkMetrics(value: unknown, path: string[]) {
  if (path.join(".") === "audio.metrics_version") return;
  if (value && typeof value === "object" && !("actual" in value && "expected" in value) && Object.keys(value).length) {
    for (const [key, child] of Object.entries(value)) checkMetrics(child, path.concat(key));
  } else assert.ok(renderedPaths.has(path.join(".")), "missing metric: " + path.join("."));
}
checkMetrics(scenario.finalMetrics, []);
assert.equal(renderedPaths.has("audio.metrics_version"), false, "schema version is not a customer-facing signal");
assert.equal(audioMetrics.metrics_version, "2.0", "schema metadata remains in the saved evidence");
assert.match(byId("metric-list").textContent, /Actual \/ expected/);

async function checkRecordings() {
  const select = byId("scenario-select");
  const play = byId("play-button");
  const expected = Buffer.from(scenario.audioData.split(",")[1], "base64");
  for (let n = 1; n <= invalid.length; n++) {
    const previous = audio.src;
    const clip = resolveObjectURL(previous);
    assert.ok(clip);
    assert.equal(clip.type, "audio/wav");
    assert.ok(expected.equals(Buffer.from(await clip.arrayBuffer())), "play the exact exported WAV");
    select.value = String(n);
    select.dispatch("change");
    assert.equal(resolveObjectURL(previous), undefined);
    assert.equal(audio.src, "");
    assert.equal(play.disabled, true);
    assert.ok(transcript.children.length > 0, "the transcript remains available");
    select.value = "0";
    select.dispatch("change");
    assert.equal(play.disabled, false);
    assert.notEqual(audio.src, previous);
  }
  URL.revokeObjectURL(audio.src);
  console.log("Viewer DOM: playback, response groups, marker navigation and visible signals passed.");
}

await checkRecordings();
