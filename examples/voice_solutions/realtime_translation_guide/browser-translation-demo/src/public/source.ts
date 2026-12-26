import { element } from "./element.ts";

const audio = element<HTMLAudioElement>("sourceAudio");
const status = element("lineText");
const caption = element("caption");
const english = audio.textTracks[0];
english.mode = "hidden";
english.addEventListener("cuechange", () => {
  const cue = english.activeCues?.[0];
  caption.textContent = cue instanceof VTTCue ? cue.text : "";
});

element("playButton").addEventListener("click", () => {
  audio.play().catch((error) => {
    // Stop can cancel play() before the recording starts.
    if (error.name !== "AbortError") status.textContent = "Could not play the recording. Try again.";
  });
});

element("stopSourceButton").addEventListener("click", () => {
  audio.pause();
  audio.currentTime = 0;
  status.textContent = "Stopped.";
});

audio.addEventListener("playing", () => {
  if (!audio.paused) status.textContent = "Playing. Share this tab and enable tab audio.";
});
audio.addEventListener("pause", () => {
  if (audio.paused && audio.currentTime > 0) status.textContent = "Paused.";
});
