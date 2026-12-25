(function () {
  "use strict";

  var recordingConfig = {"pattern": "Input & output"};
  var audio = document.getElementById("conversation-audio") as HTMLAudioElement;
  var elements = {
    eventLaneLabel: document.getElementById("event-lane-label"),
    play: document.getElementById("play-button") as HTMLButtonElement,
    playHint: document.getElementById("play-hint-text"),
    speed: document.getElementById("speed-button"),
    currentTime: document.getElementById("current-time"),
    duration: document.getElementById("duration"),
    timeline: document.getElementById("timeline-stage"),
    ruler: document.getElementById("time-ruler"),
    caller: document.getElementById("caller-track"),
    assistant: document.getElementById("assistant-track"),
    events: document.getElementById("events-track"),
    playhead: document.getElementById("playhead"),
    caption: document.getElementById("timeline-caption"),
    tickCaption: document.getElementById("tick-caption"),
    transcript: document.getElementById("transcript-list"),
    turns: document.getElementById("turn-count"),
    selectedLabel: document.getElementById("selected-label"),
    selectedDetail: document.getElementById("selected-detail"),
    eventList: document.getElementById("event-list"),
    error: document.getElementById("playback-error")
  };
  var speeds = [1, 1.25, 1.5, 2, 0.75];
  var state = {scenario: null, timeMs: 0, speedIndex: 0, frame: 0, selectedEvent: null, bufferBottom: 0};
  var pendingSeek = null;

  function readScenario() {
    var data = JSON.parse(document.getElementById("recording").textContent);
    if (!data) return null;
    // Guardrail recordings store seconds; the RUN timeline uses milliseconds.
    var turns = data.transcript.map(function (turn) {
      return {role: turn.speaker === "Agent" ? "assistant" : "caller", speaker: turn.speakerLabel || turn.speaker,
        startMs: Math.round(turn.start * 1000), endMs: Math.round(turn.end * 1000), text: turn.text, note: turn.note};
    });
    return {
      pattern: recordingConfig.pattern, recording: data, turns: turns,
      events: data.events.filter(function (event) { return !["discard", "processing"].includes(event.kind); }).map(function (event) {
        return {timeMs: Math.round(event.time * 1000), label: event.label, kind: event.kind, detail: event.detail};
      }),
      buffers: (data.buffers || []).concat(data.bufferCarryover || []).sort(function (a, b) { return a.start - b.start; }).map(function (buffer) {
        return {startMs: Math.round(buffer.start * 1000), endMs: Math.round(buffer.end * 1000),
          targetSeconds: buffer.targetSeconds, label: buffer.label, kind: buffer.kind};
      }),
      waveform: {durationMs: Math.round(data.duration * 1000), caller: data.callerPeaks, assistant: data.agentPeaks},
      tracks: {caller: turns.filter(function (turn) { return turn.role === "caller"; }),
        assistant: turns.filter(function (turn) { return turn.role === "assistant"; })}
    };
  }

  function create<K extends keyof HTMLElementTagNameMap>(tag: K, className?: string, text?: string) {
    var element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined) element.textContent = text;
    return element;
  }

  function formatClock(milliseconds) {
    var total = Math.max(0, milliseconds || 0) / 1000;
    var minutes = Math.floor(total / 60);
    var seconds = Math.floor(total % 60);
    return String(minutes) + ":" + String(seconds).padStart(2, "0");
  }

  function formatLatency(milliseconds) {
    return (Math.max(0, milliseconds || 0) / 1000).toFixed(2) + " s";
  }

  function durationMs() {
    return Math.max(1, state.scenario.waveform.durationMs);
  }

  function percent(milliseconds) {
    return Math.max(0, Math.min(100, (milliseconds / durationMs()) * 100));
  }

  function setPlaying(playing) {
    elements.play.classList.toggle("is-playing", playing);
    elements.play.setAttribute("aria-label", playing ? "Pause demo" : "Play demo");
    elements.playHint.textContent = playing ? "Click to pause demo" : "Click to play demo";
    if (playing) {
      if (!state.frame) animatePlayhead();
    } else if (state.frame) {
      cancelAnimationFrame(state.frame);
      state.frame = 0;
    }
  }

  function animatePlayhead() {
    state.timeMs = audio.currentTime * 1000;
    updatePlayhead();
    highlightTurn();
    if (!audio.paused && !audio.ended) state.frame = requestAnimationFrame(animatePlayhead);
  }

  function updatePlayhead() {
    var canvas = elements.caller.getBoundingClientRect();
    var stage = elements.timeline.getBoundingClientRect();
    var left = canvas.left - stage.left + canvas.width * Math.min(1, state.timeMs / durationMs());
    elements.playhead.style.left = left + "px";
    elements.currentTime.textContent = formatClock(state.timeMs);
  }

  function makeRegion(item, role) {
    var region = create("div", "speech-region " + role);
    region.style.left = percent(item.startMs) + "%";
    region.style.width = Math.max(0.18, percent(item.endMs) - percent(item.startMs)) + "%";
    region.title = item.text || (role === "caller" ? "Caller speech" : "Agent speech");
    if (item.action) region.dataset.action = item.action;
    return region;
  }

  function drawWaveform(container, role) {
    var samples = state.scenario.waveform[role] || [];
    var maximum = Math.max.apply(null, samples.concat([0.035]));
    var namespace = "http://www.w3.org/2000/svg";
    var svg = document.createElementNS(namespace, "svg");
    svg.setAttribute("class", "waveform " + role);
    svg.setAttribute("viewBox", "0 0 1000 100");
    svg.setAttribute("preserveAspectRatio", "none");
    svg.setAttribute("aria-hidden", "true");

    samples.forEach(function (sample, index) {
      var height = sample ? Math.max(4, (sample / maximum) * 67) : 1;
      var x = ((index + 0.5) / samples.length) * 1000;
      var line = document.createElementNS(namespace, "line");
      line.setAttribute("x1", x.toFixed(2));
      line.setAttribute("x2", x.toFixed(2));
      line.setAttribute("y1", ((100 - height) / 2).toFixed(2));
      line.setAttribute("y2", ((100 + height) / 2).toFixed(2));
      line.setAttribute("stroke", "currentColor");
      line.setAttribute("stroke-width", sample ? "1.1" : "0.7");
      line.setAttribute("stroke-opacity", sample ? "0.83" : "0.21");
      svg.appendChild(line);
    });
    container.appendChild(svg);
  }

  function renderTrack(container, role) {
    container.replaceChildren();
    state.scenario.tracks[role].forEach(function (item) {
      container.appendChild(makeRegion(item, role));
    });
    drawWaveform(container, role);
  }

  function selectEvent(index) {
    if (index === state.selectedEvent) return;
    state.selectedEvent = index;
    var item = state.scenario.events[index];
    elements.selectedLabel.textContent = item.label;
    elements.selectedDetail.textContent = item.detail;
    document.querySelectorAll<HTMLElement>("[data-event-index]").forEach(function (button) {
      var selected = Number(button.dataset.eventIndex) === index;
      button.classList.toggle("is-selected", selected);
      button.setAttribute("aria-pressed", String(selected));
    });
  }

  function addEventControl(element, item, index) {
    element.type = "button";
    element.dataset.eventIndex = String(index);
    element.setAttribute("aria-label", "Seek to " + item.label + " at " + formatLatency(item.timeMs));
    element.addEventListener("click", function (event) {
      event.stopPropagation();
      seek(item.timeMs);
      selectEvent(index);
    });
  }

  function renderEvents() {
    var events = state.scenario.events;
    elements.events.replaceChildren();
    elements.eventList.replaceChildren();
    events.forEach(function (item, index) {
      if (!["buffer", "discard", "carried", "processing"].includes(item.kind)) {
        var variant = item.kind === "detected" ? "is-blocked" : "is-completed";
        var marker = create("button", "event-marker " + variant);
        marker.style.left = percent(item.timeMs) + "%";
        marker.title = item.label;
        marker.dataset.timeMs = String(item.timeMs);
        marker.appendChild(create("span", "event-marker-label", item.label));
        addEventControl(marker, item, index);
        elements.events.appendChild(marker);
      }
      var row = create("button", "tool-row tool-seek");
      row.appendChild(create("span", "", item.label));
      row.appendChild(create("span", "", formatLatency(item.timeMs)));
      addEventControl(row, item, index);
      elements.eventList.appendChild(row);
    });
    state.scenario.buffers.forEach(function (buffer) {
      var index = events.findIndex(function (item) {
        return item.label === buffer.label && item.timeMs === buffer.startMs;
      });
      if (index < 0 || buffer.endMs <= buffer.startMs) return;
      var span = create("button", "buffer-span is-" + buffer.kind);
      span.style.left = percent(buffer.startMs) + "%";
      span.style.width = (percent(buffer.endMs) - percent(buffer.startMs)) + "%";
      span.dataset.start = String(buffer.startMs);
      span.dataset.end = String(buffer.endMs);
      span.title = buffer.label;
      var progress = create("span", "buffer-progress");
      progress.setAttribute("aria-hidden", "true");
      if (buffer.kind === "buffer") span.appendChild(progress);
      span.appendChild(create("span", "buffer-label", buffer.label));
      addEventControl(span, events[index], index);
      elements.events.appendChild(span);
    });
    layoutBufferLabels();
    layoutEventMarkers();
  }

  function layoutBufferLabels() {
    var width = elements.events.clientWidth;
    var lanes = [];
    var placements = [];
    elements.events.querySelectorAll<HTMLElement>(".buffer-span").forEach(function (span) {
      var label = span.querySelector<HTMLElement>(".buffer-label");
      label.style.width = "max-content";
      label.style.maxWidth = Math.max(0, Math.min(210, width - 12)) + "px";
      var bounds = label.getBoundingClientRect();
      var start = Number.parseFloat(span.style.left) / 100 * width;
      var end = start + Number.parseFloat(span.style.width) / 100 * width;
      var center = Math.max(bounds.width / 2 + 4, Math.min(width - bounds.width / 2 - 4, (start + end) / 2));
      var left = Math.min(start, center - bounds.width / 2) - 6;
      var right = Math.max(end, center + bounds.width / 2) + 6;
      var lane = 0;
      while (lanes[lane] && lanes[lane].right > left) lane += 1;
      if (!lanes[lane]) lanes[lane] = {right: 0, height: 0};
      lanes[lane].right = right;
      lanes[lane].height = Math.max(lanes[lane].height, Math.ceil(bounds.height) + 14);
      placements.push({span: span, label: label, lane: lane, offset: center - start});
    });
    var top = 8;
    var laneTops = lanes.map(function (lane) {
      var laneTop = top;
      top += lane.height;
      return laneTop;
    });
    placements.forEach(function (placement) {
      placement.span.style.top = laneTops[placement.lane] + "px";
      placement.label.style.left = placement.offset + "px";
    });
    state.bufferBottom = top;
  }

  function layoutEventMarkers() {
    var trackWidth = elements.events.clientWidth;
    var lanes = [];
    var placements = [];
    var markers = Array.from(elements.events.querySelectorAll<HTMLElement>(".event-marker"));
    markers.sort(function (left, right) {
      return Number(left.dataset.timeMs) - Number(right.dataset.timeMs);
    });
    markers.forEach(function (marker) {
      var center = (Number(marker.dataset.timeMs) / durationMs()) * trackWidth;
      // Keep the dot at its timestamp and wrap the label within the remaining width.
      marker.style.maxWidth = Math.max(0, trackWidth - center + 3.5 - 1) + "px";
      var bounds = marker.getBoundingClientRect();
      var left = center - 3.5 - 7;
      var right = center - 3.5 + bounds.width + 7;
      var lane = 0;
      while (lanes[lane] && lanes[lane].right > left) lane += 1;
      if (!lanes[lane]) lanes[lane] = {right: 0, height: 0};
      lanes[lane].right = right;
      lanes[lane].height = Math.max(lanes[lane].height, Math.ceil(bounds.height));
      placements.push({marker: marker, lane: lane});
    });
    // Each lane must accommodate its tallest wrapped label.
    var top = (state.bufferBottom || 0) + 8;
    var laneTops = lanes.map(function (lane) {
      var laneTop = top;
      top += Math.max(20, lane.height + 2);
      return laneTop;
    });
    placements.forEach(function (placement) {
      placement.marker.dataset.lane = String(placement.lane);
      placement.marker.style.top = laneTops[placement.lane] + "px";
    });
    var minimum = window.matchMedia("(max-width: 720px)").matches ? 48 : 55;
    elements.events.parentElement.style.minHeight = Math.max(minimum, top + 5) + "px";
  }

  function renderRuler() {
    var count = Math.min(7, Math.max(4, Math.ceil(durationMs() / 7000)));
    elements.ruler.replaceChildren();
    for (var index = 0; index <= count; index += 1) {
      var mark = create("span", "ruler-mark", formatClock((index / count) * durationMs()));
      mark.style.left = ((index / count) * 100).toFixed(2) + "%";
      elements.ruler.appendChild(mark);
    }
  }

  function transcriptRow(turn) {
    var item = create("div", "transcript-row");
    var time = create("span", "transcript-time", formatClock(turn.startMs));
    var copy = create("div", "transcript-copy");
    var role = create("div", "transcript-role " + turn.role, turn.speaker.toUpperCase());
    copy.appendChild(role);
    copy.appendChild(create("p", "transcript-text", turn.text));
    if (turn.note) copy.appendChild(create("p", "transcript-note", turn.note));
    item.appendChild(time);
    item.appendChild(copy);
    item.dataset.start = String(turn.startMs);
    item.dataset.end = String(turn.endMs);
    item.tabIndex = 0;
    item.setAttribute("role", "button");
    item.setAttribute(
      "aria-label",
      "Seek to " + turn.speaker + " at " + formatClock(turn.startMs),
    );
    item.addEventListener("click", function () {
      seek(turn.startMs);
    });
    item.addEventListener("keydown", function (event) {
      if (event.key === "Enter" || event.key === " ") {
        event.preventDefault();
        event.stopPropagation();
        seek(turn.startMs);
      }
    });
    return item;
  }

  function highlightTurn() {
    elements.events.querySelectorAll<HTMLElement>(".buffer-span").forEach(function (span) {
      var start = Number(span.dataset.start);
      var end = Number(span.dataset.end);
      var progress = Math.max(0, Math.min(1, (state.timeMs - start) / (end - start)));
      span.style.setProperty("--buffer-progress", String(progress * 100) + "%");
      span.classList.toggle("is-buffering", state.timeMs >= start && state.timeMs < end);
    });
    var rows = elements.transcript.querySelectorAll<HTMLElement>(".transcript-row");
    rows.forEach(function (row) {
      var start = Number(row.dataset.start);
      var end = Number(row.dataset.end);
      row.classList.toggle("is-active", state.timeMs >= start && state.timeMs <= end);
    });
    // A redirect and a buffer can start together. Keep the user's choice after a paused seek.
    var selected = state.scenario.events[state.selectedEvent];
    if (audio.paused && selected && Math.abs(state.timeMs - selected.timeMs) <= 0.5) return;
    var last = -1;
    state.scenario.events.forEach(function (event, index) { if (event.timeMs <= state.timeMs + 0.5) last = index; });
    if (last >= 0) selectEvent(last);
    else {
      state.selectedEvent = null;
      elements.selectedLabel.textContent = "Input monitoring";
      elements.selectedDetail.textContent = "The caller’s transcript is checked as it arrives. Select an event to read what happens at that point.";
      document.querySelectorAll<HTMLElement>("[data-event-index]").forEach(function (button) {
        button.classList.remove("is-selected");
        button.setAttribute("aria-pressed", "false");
      });
    }
  }

  function seek(milliseconds) {
    var limited = Math.max(0, Math.min(durationMs(), milliseconds));
    state.timeMs = limited;
    if (audio.readyState >= 1) audio.currentTime = limited / 1000;
    else pendingSeek = limited;
    updatePlayhead();
    highlightTurn();
  }

  function togglePlayback() {
    if (!audio.paused) {
      audio.pause();
      return;
    }
    var activeScenario = state.scenario;
    var result = audio.play();
    if (result && result.catch) {
      result.catch(function (error) {
        if (activeScenario !== state.scenario || error.name === "AbortError") return;
        setPlaying(false);
        elements.error.textContent = "Audio could not play. You can still inspect the timeline.";
      });
    }
  }

  elements.play.addEventListener("click", togglePlayback);
  elements.speed.addEventListener("click", function () {
    state.speedIndex = (state.speedIndex + 1) % speeds.length;
    audio.playbackRate = speeds[state.speedIndex];
    elements.speed.textContent = String(speeds[state.speedIndex]) + "×";
  });
  elements.timeline.addEventListener("click", function (event) {
    if ((event.target as Element).closest(".track-label")) return;
    var bounds = elements.caller.getBoundingClientRect();
    var ratio = Math.max(0, Math.min(1, (event.clientX - bounds.left) / bounds.width));
    seek(ratio * durationMs());
  });
  elements.timeline.addEventListener("keydown", function (event) {
    if (event.key === "ArrowRight" || event.key === "ArrowLeft") {
      event.preventDefault();
      seek(state.timeMs + (event.key === "ArrowRight" ? 5000 : -5000));
    }
  });
  document.addEventListener("keydown", function (event) {
    if (event.code !== "Space") return;
    if ((event.target as Element).closest("select, input, textarea, button, summary")) return;
    event.preventDefault();
    togglePlayback();
  });
  audio.addEventListener("play", function () {
    setPlaying(!audio.paused);
  });
  audio.addEventListener("pause", function () {
    setPlaying(false);
  });
  audio.addEventListener("ended", function () {
    setPlaying(false);
  });
  audio.addEventListener("timeupdate", function () {
    state.timeMs = pendingSeek === null ? audio.currentTime * 1000 : pendingSeek;
    updatePlayhead();
    highlightTurn();
  });
  audio.addEventListener("loadedmetadata", function () {
    if (pendingSeek !== null) {
      var target = pendingSeek;
      pendingSeek = null;
      seek(target);
    }
  });
  audio.addEventListener("error", function () {
    if (!audio.error) return;
    elements.error.textContent = "The audio could not load. The transcript and guardrail events are available below.";
    elements.play.disabled = true;
  });
  window.addEventListener("resize", function () {
    layoutBufferLabels();
    layoutEventMarkers();
    updatePlayhead();
  });

  function initializeRecording() {
    var scenario = readScenario();
    if (!scenario) return;
    audio.pause();
    state.scenario = scenario;
    state.timeMs = 0;
    state.selectedEvent = null;
    pendingSeek = null;
    elements.error.textContent = "";
    elements.play.disabled = false;
    audio.load();
    audio.playbackRate = speeds[state.speedIndex];
    setPlaying(false);
    document.title = scenario.recording.title;
    if (scenario.recording.stream) {
      elements.caption.textContent = "Continuous between stops · 1.11 s buffer · synthetic voices";
    }
    elements.eventLaneLabel.textContent = "Checks & playback";
    elements.duration.textContent = formatClock(durationMs());
    elements.turns.textContent = String(scenario.turns.length) + " turns";
    renderRuler();
    renderTrack(elements.caller, "caller");
    renderTrack(elements.assistant, "assistant");
    renderEvents();
    elements.transcript.replaceChildren();
    scenario.turns.forEach(function (turn) {
      var group = create("li", "conversation-turn");
      group.appendChild(transcriptRow(turn));
      elements.transcript.appendChild(group);
    });
    elements.selectedLabel.textContent = "";
    elements.selectedDetail.textContent = "";
    highlightTurn();
    updatePlayhead();
  }

  elements.caption.textContent = "Caller and agent · synthetic voices";
  elements.tickCaption.textContent = "Scripted event timing";
  initializeRecording();
})();
