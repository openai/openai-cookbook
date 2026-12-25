import { element } from "./element.ts";
import { buildAudioMixState } from "./audio-mix.ts";
import { buildDisplayMediaOptions } from "./capture-options.ts";

const TRANSLATION_CALL_URL =
  "https://api.openai.com/v1/realtime/translations/calls";

const OUTPUT_TRANSCRIPT_EVENTS = new Set(["session.output_transcript.delta"]);
const INPUT_TRANSCRIPT_EVENTS = new Set(["session.input_transcript.delta"]);

const targetLanguage = element<HTMLSelectElement>("targetLanguage");
const startButton = element<HTMLButtonElement>("startButton");
const stopButton = element<HTMLButtonElement>("stopButton");
const audioMix = element<HTMLInputElement>("audioMix");
const mixValue = element("mixValue");
const originalMixLabel = element("originalMixLabel");
const translatedMixLabel = element("translatedMixLabel");
const statusDot = element("statusDot");
const statusText = element("statusText");
const inputMeter = element<HTMLMeterElement>("inputMeter");
const queueProgress = element<HTMLProgressElement>("queueProgress");
const translatedTranscript = element("translatedTranscript");
const eventLog = element("eventLog");
const captureState = element("captureState");
const chunksSent = element("chunksSent");
const activeInputFrames = element("activeInputFrames");
const peakInputLevel = element("peakInputLevel");
const outputAudioDeltas = element("outputAudioDeltas");
const transcriptDeltas = element("transcriptDeltas");
const lastEventType = element("lastEventType");

let run: AbortController | null = null;
let captureStream: MediaStream | null = null;
let meterContext: AudioContext | null = null;
let meterSource: MediaStreamAudioSourceNode | null = null;
let meterAnalyser: AnalyserNode | null = null;
let meterTimer: number | null = null;
let sourceAudio: HTMLAudioElement | null = null;
let translatedAudio: HTMLAudioElement | null = null;
let diagnostics = createEmptyDiagnostics();

applyAudioMix();

audioMix.addEventListener("input", () => {
  applyAudioMix();
});

startButton.addEventListener("click", async () => {
  if (run) return;
  run = new AbortController();
  const { signal } = run;
  clearTranscript();
  resetDiagnostics();
  setControls({ running: true });
  setStatus("Pick a browser tab with audio", "idle");

  try {
    const stream = await captureTabAudio(signal);
    if (signal.aborted) {
      stopTracks(stream);
      return;
    }
    captureStream = stream;
    startSourceAudio(captureStream, signal);
    startInputMeter(captureStream);

    setStatus("Creating Realtime Translation session", "idle");
    const session = await createSession(targetLanguage.value, signal);
    signal.throwIfAborted();

    setStatus("Connecting WebRTC", "idle");
    await connectRealtimeTranslation(session, stream, signal);
  } catch (error) {
    if (signal.aborted) return;
    logEvent("error", error instanceof Error ? error.message : String(error));
    stop("Stopped after startup error", "error");
  }
});

stopButton.addEventListener("click", () => {
  stop("Stopped", "idle");
});

async function createSession(language: string, signal: AbortSignal) {
  const response = await fetch("/session", {
    signal: AbortSignal.any([signal, AbortSignal.timeout(20_000)]),
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ targetLanguage: language }),
  });

  const body = await response.json();
  if (!response.ok) {
    throw new Error(body.error ?? "Failed to create session.");
  }

  return body;
}

async function connectRealtimeTranslation(session: { client_secret: string }, stream: MediaStream, signal: AbortSignal) {
  const peerConnection = new RTCPeerConnection();
  signal.addEventListener("abort", () => peerConnection.close(), { once: true });
  const dataChannel = peerConnection.createDataChannel("oai-events");

  translatedAudio = new Audio();
  translatedAudio.autoplay = true;
  translatedAudio.setAttribute("playsinline", "");
  applyAudioMix();

  peerConnection.onconnectionstatechange = () => {
    if (signal.aborted) return;
    diagnostics.connectionState = peerConnection.connectionState;
    if (diagnostics.connectionState === "failed" || diagnostics.connectionState === "closed") {
      stop("WebRTC disconnected", "error");
      return;
    }
    if (diagnostics.connectionState === "connected") {
      setStatus("Translating tab audio", "live");
    }
    chunksSent.textContent = diagnostics.connectionState;
    logEvent("webrtc.connection", diagnostics.connectionState);
    updateDiagnostics();
  };

  peerConnection.oniceconnectionstatechange = () => {
    if (signal.aborted) return;
    diagnostics.iceConnectionState = peerConnection.iceConnectionState;
    queueProgress.value =
      diagnostics.iceConnectionState === "connected" ||
      diagnostics.iceConnectionState === "completed"
        ? 1
        : 0;
    updateDiagnostics();
  };

  peerConnection.ontrack = ({ streams, track }) => {
    if (signal.aborted || !translatedAudio) return;
    diagnostics.remoteAudioTracks += 1;
    outputAudioDeltas.textContent = String(diagnostics.remoteAudioTracks);
    translatedAudio.srcObject = streams[0] ?? new MediaStream([track]);
    applyAudioMix();
    void translatedAudio.play().catch(() => {
      if (!signal.aborted) stop("Allow audio playback and try again", "error");
    });
    logEvent("remote.audio", "track received");
    updateDiagnostics();
  };

  dataChannel.onopen = () => {
    if (signal.aborted) return;
    diagnostics.dataChannelState = dataChannel.readyState;
    activeInputFrames.textContent = diagnostics.dataChannelState;
    logEvent("datachannel.open", "ok");
    updateDiagnostics();
  };
  dataChannel.onclose = () => {
    if (!signal.aborted) stop("Translation channel closed", "idle");
  };
  dataChannel.onerror = () => {
    if (!signal.aborted) stop("Translation channel error", "error");
  };
  dataChannel.addEventListener("message", handleRealtimeEvent, { signal });

  for (const track of stream.getAudioTracks()) {
    peerConnection.addTrack(track, stream);
  }

  const offer = await peerConnection.createOffer();
  await peerConnection.setLocalDescription(offer);
  signal.throwIfAborted();

  const sdpResponse = await fetch(TRANSLATION_CALL_URL, {
    signal: AbortSignal.any([signal, AbortSignal.timeout(20_000)]),
    redirect: "error",
    method: "POST",
    headers: {
      Authorization: `Bearer ${session.client_secret}`,
      "Content-Type": "application/sdp",
    },
    body: offer.sdp,
  });

  if (!sdpResponse.ok) {
    throw new Error(`Translation call failed (HTTP ${sdpResponse.status}).`);
  }

  await peerConnection.setRemoteDescription({
    type: "answer",
    sdp: await sdpResponse.text(),
  });
}

function stopTracks(stream: MediaStream) {
  for (const track of stream.getTracks()) track.stop();
}

async function captureTabAudio(signal: AbortSignal) {
  if (!navigator.mediaDevices?.getDisplayMedia) {
    throw new Error("This browser does not support tab audio capture.");
  }

  const supportedConstraints =
    navigator.mediaDevices.getSupportedConstraints?.() ?? {};
  const stream = await navigator.mediaDevices.getDisplayMedia(
    buildDisplayMediaOptions(supportedConstraints),
  );
  if (signal.aborted) return stream;

  const audioTracks = stream.getAudioTracks();
  const videoTracks = stream.getVideoTracks();

  if (audioTracks.length === 0) {
    stopTracks(stream);
    throw new Error("No tab audio was shared. Pick a Chrome tab and enable tab audio.");
  }

  audioTracks[0].addEventListener(
    "ended",
    () => {
      void stop("Tab audio sharing ended", "idle");
    },
    { once: true, signal },
  );

  const audioSettings: MediaTrackSettings & { suppressLocalAudioPlayback?: boolean } = audioTracks[0].getSettings?.() ?? {};
  const suppressed =
    typeof audioSettings.suppressLocalAudioPlayback === "boolean"
      ? String(audioSettings.suppressLocalAudioPlayback)
      : "unknown";
  captureState.textContent = `audio=${audioTracks[0].readyState}, video=${videoTracks.length}, suppressed=${suppressed}`;
  logEvent(
    "capture.started",
    `audio tracks=${audioTracks.length}, video tracks=${videoTracks.length}, suppressed=${suppressed}`,
  );

  return stream;
}

function startInputMeter(stream: MediaStream) {
  meterContext = new AudioContext();
  meterSource = meterContext.createMediaStreamSource(stream);
  meterAnalyser = meterContext.createAnalyser();
  meterAnalyser.fftSize = 2048;
  meterSource.connect(meterAnalyser);

  const samples = new Float32Array(meterAnalyser.fftSize);
  meterTimer = window.setInterval(() => {
    if (!meterAnalyser) return;
    meterAnalyser.getFloatTimeDomainData(samples);
    let sum = 0;
    for (const sample of samples) {
      sum += sample * sample;
    }
    const rms = Math.sqrt(sum / samples.length);
    inputMeter.value = Math.min(1, rms * 12);
    diagnostics.peakInputLevel = Math.max(diagnostics.peakInputLevel, rms);
    peakInputLevel.textContent = diagnostics.peakInputLevel.toFixed(3);
  }, 100);
}

function startSourceAudio(stream: MediaStream, signal: AbortSignal) {
  sourceAudio = new Audio();
  sourceAudio.autoplay = true;
  sourceAudio.setAttribute("playsinline", "");
  sourceAudio.srcObject = stream;
  applyAudioMix();

  void sourceAudio.play().catch(() => {
    if (!signal.aborted) logEvent("source.audio.play", "Original audio playback blocked.");
  });
}

function applyAudioMix() {
  const mix = buildAudioMixState(audioMix.value);

  audioMix.value = String(mix.translatedPercent);
  mixValue.textContent = mix.valueLabel;
  originalMixLabel.textContent = mix.originalLabel;
  translatedMixLabel.textContent = mix.translatedLabel;

  if (sourceAudio) {
    sourceAudio.volume = mix.originalVolume;
  }
  if (translatedAudio) {
    translatedAudio.volume = mix.translatedVolume;
  }
}

function handleRealtimeEvent(message: MessageEvent<string>) {
  let event: { type: string; delta?: string };
  try {
    event = JSON.parse(message.data);
  } catch {
    logEvent("message", "Received non-JSON data channel message.");
    return;
  }

  diagnostics.lastEventType = event.type;
  lastEventType.textContent = event.type;

  if (event.type === "error") {
    stop("Translation session failed", "error");
    return;
  }
  if (event.type === "session.closed") {
    stop("Translation session ended", "idle");
    return;
  }

  if (OUTPUT_TRANSCRIPT_EVENTS.has(event.type) && typeof event.delta === "string") {
    diagnostics.transcriptDeltas += 1;
    appendTranslatedText(event.delta);
    updateDiagnostics();
    return;
  }

  if (INPUT_TRANSCRIPT_EVENTS.has(event.type) && typeof event.delta === "string") {
    logEvent("input", event.delta);
    return;
  }

  if (
    event.type === "session.created" ||
    event.type === "session.updated" ||
    event.type === "output_audio_buffer.started"
  ) {
    logEvent(event.type, "ok");
  }

  updateDiagnostics();
}

function stop(message: string, state = "idle") {
  if (!run) return;
  run.abort();
  run = null;
  if (meterTimer) {
    window.clearInterval(meterTimer);
    meterTimer = null;
  }

  meterSource?.disconnect();
  meterAnalyser?.disconnect();
  meterSource = null;
  meterAnalyser = null;

  if (meterContext && meterContext.state !== "closed") {
    void meterContext.close();
  }
  meterContext = null;

  if (sourceAudio) {
    sourceAudio.pause();
    sourceAudio.srcObject = null;
  }
  sourceAudio = null;

  if (captureStream) stopTracks(captureStream);
  captureStream = null;

  if (translatedAudio) {
    translatedAudio.pause();
    translatedAudio.srcObject = null;
  }
  translatedAudio = null;

  inputMeter.value = 0;
  queueProgress.value = 0;
  captureState.textContent = "Stopped";
  diagnostics.connectionState = "closed";
  diagnostics.dataChannelState = "closed";
  updateDiagnostics();
  setControls({ running: false });
  setStatus(message, state);
}

function setControls({ running }: { running: boolean }) {
  startButton.disabled = running;
  stopButton.disabled = !running;
  targetLanguage.disabled = running;
}

function setStatus(message: string, state: string) {
  statusText.textContent = message;
  statusDot.className = `status-dot ${state === "live" ? "live" : ""} ${
    state === "error" ? "error" : ""
  }`;
}

function appendTranslatedText(text: string) {
  translatedTranscript.textContent += text;
  translatedTranscript.scrollTop = translatedTranscript.scrollHeight;
}

function clearTranscript() {
  translatedTranscript.textContent = "";
}

function createEmptyDiagnostics() {
  return {
    connectionState: "new",
    dataChannelState: "connecting",
    iceConnectionState: "new",
    lastEventType: "none",
    peakInputLevel: 0,
    remoteAudioTracks: 0,
    transcriptDeltas: 0,
  };
}

function resetDiagnostics() {
  diagnostics = createEmptyDiagnostics();
  captureState.textContent = "Starting";
  eventLog.textContent = "";
  updateDiagnostics();
}

function updateDiagnostics() {
  chunksSent.textContent = diagnostics.connectionState;
  activeInputFrames.textContent = diagnostics.dataChannelState;
  peakInputLevel.textContent = diagnostics.peakInputLevel.toFixed(3);
  outputAudioDeltas.textContent = String(diagnostics.remoteAudioTracks);
  transcriptDeltas.textContent = String(diagnostics.transcriptDeltas);
  lastEventType.textContent = diagnostics.lastEventType;
}

function logEvent(type: string, detail: string) {
  const entry = document.createElement("div");
  entry.className = "log-entry";
  entry.textContent = `[${new Date().toLocaleTimeString()}] ${type}: ${detail}`;
  eventLog.append(entry);
  eventLog.scrollTop = eventLog.scrollHeight;
}
