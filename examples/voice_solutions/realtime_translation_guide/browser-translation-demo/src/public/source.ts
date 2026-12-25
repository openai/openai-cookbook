import { element } from "./element.ts";
const sourceAudio = element<HTMLAudioElement>("sourceAudio");
const playButton = element("playButton");
const stopSourceButton = element("stopSourceButton");
const lineText = element("lineText");
const caption = element("caption");
const english = sourceAudio.textTracks[0];
english.mode = "hidden";
english.addEventListener("cuechange", () => {
  caption.textContent = (english.activeCues?.[0] as VTTCue | undefined)?.text ?? "";
});

playButton.addEventListener("click", async () => {
  await sourceAudio.play();
  lineText.textContent = "Playing the looping source audio file.";
});

stopSourceButton.addEventListener("click", () => {
  sourceAudio.pause();
  sourceAudio.currentTime = 0;
  lineText.textContent = "Stopped.";
});

sourceAudio.addEventListener("play", () => {
  lineText.textContent = "Playing. Share this tab and enable tab audio.";
});
