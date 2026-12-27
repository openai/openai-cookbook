const captureOptions = {
  video: { displaySurface: "browser" },
  audio: {
    echoCancellation: false,
    noiseSuppression: false,
    autoGainControl: false,
    suppressLocalAudioPlayback: true,
  },
  selfBrowserSurface: "exclude",
  monitorTypeSurfaces: "exclude",
  systemAudio: "exclude",
  surfaceSwitching: "include",
} as const;

export async function captureTab(signal: AbortSignal, onEnded: () => void) {
  const devices = navigator.mediaDevices;
  if (!devices?.getDisplayMedia) throw new Error("This browser does not support tab audio capture.");

  const stream = await devices.getDisplayMedia(captureOptions);
  const release = () => {
    for (const track of stream.getTracks()) track.stop();
  };
  const [audio] = stream.getAudioTracks();
  const [video] = stream.getVideoTracks();
  // Picker options are hints. Check the actual surface before requesting a session.
  const liveTab = video?.readyState === "live" && video.getSettings().displaySurface === "browser";
  if (signal.aborted || !liveTab || audio?.readyState !== "live") {
    release();
    signal.throwIfAborted();
    throw new Error("No tab audio was shared. Pick a Chrome tab and enable tab audio.");
  }
  signal.addEventListener("abort", release, { once: true });
  for (const track of [audio, video]) track.addEventListener("ended", onEnded, { once: true, signal });
  const settings = audio.getSettings();
  const suppressed =
    "suppressLocalAudioPlayback" in settings ? settings.suppressLocalAudioPlayback : "unknown";
  return {
    stream: new MediaStream([audio]),
    description: `tab audio live, suppressed=${suppressed}`,
  };
}

export function monitorInput(stream: MediaStream, signal: AbortSignal, onLevel: (rms: number) => void) {
  const context = new AudioContext();
  signal.addEventListener("abort", () => void context.close(), { once: true });
  const analyser = context.createAnalyser();
  context.createMediaStreamSource(stream).connect(analyser);
  const samples = new Float32Array(analyser.fftSize);
  const timer = window.setInterval(() => {
    analyser.getFloatTimeDomainData(samples);
    let sum = 0;
    for (const sample of samples) sum += sample * sample;
    onLevel(Math.sqrt(sum / samples.length));
  }, 100);
  signal.addEventListener("abort", () => window.clearInterval(timer), { once: true });
}

export function createPlayers(signal: AbortSignal) {
  const original = new Audio();
  const translated = new Audio();
  signal.addEventListener(
    "abort",
    () => {
      for (const player of [original, translated]) {
        player.pause();
        player.srcObject = null;
      }
    },
    { once: true },
  );

  return {
    playOriginal(stream: MediaStream) {
      original.srcObject = stream;
      return original.play();
    },
    playTranslated(stream: MediaStream) {
      translated.srcObject = stream;
      return translated.play();
    },
    setMix(percent: number) {
      original.volume = (100 - percent) / 100;
      translated.volume = percent / 100;
    },
  };
}
