import { useCallback, useEffect, useRef, useState } from "react";
import { DEFAULT_TRANSLATED_MIX } from "./audio-mix.ts";
import { captureTab, createPlayers, monitorInput } from "./media.ts";

const initial = {
  status: "Stopped",
  running: false,
  error: false,
  capture: "Not started",
  connection: "new",
  channel: "closed",
  iceConnected: false,
  level: 0,
  peak: 0,
  remoteTracks: 0,
  transcript: "",
  deltas: 0,
  lastEvent: "none",
  log: "",
};

export type TranslationState = typeof initial;

interface Run {
  controller: AbortController;
  players: ReturnType<typeof createPlayers>;
}

export function useTranslation() {
  const active = useRef<Run | null>(null);
  const [state, setState] = useState(initial);
  const [mix, setMix] = useState(DEFAULT_TRANSLATED_MIX);

  const stop = useCallback((status = "Stopped", error = false) => {
    if (!active.current) return;
    active.current.controller.abort();
    active.current = null;
    setState((previous) => ({
      ...previous,
      status,
      error,
      running: false,
      capture: "Stopped",
      connection: "closed",
      channel: "closed",
      iceConnected: false,
      level: 0,
    }));
  }, []);

  useEffect(() => {
    const end = () => stop();
    window.addEventListener("pagehide", end);
    return () => {
      window.removeEventListener("pagehide", end);
      stop();
    };
  }, [stop]);

  function changeMix(percent: number) {
    setMix(percent);
    active.current?.players.setMix(percent);
  }

  async function start(language: string) {
    if (active.current) return;
    const controller = new AbortController();
    const { signal } = controller;
    const players = createPlayers(signal);
    active.current = { controller, players };
    players.setMix(mix);
    setState({ ...initial, running: true, status: "Pick a browser tab with audio", capture: "Starting" });

    function update(changes: Partial<TranslationState>) {
      if (!signal.aborted) setState((previous) => ({ ...previous, ...changes }));
    }

    function log(type: string, detail: string) {
      if (signal.aborted) return;
      const entry = `[${new Date().toLocaleTimeString()}] ${type}: ${detail}\n`;
      setState((previous) => ({ ...previous, log: previous.log + entry }));
    }

    try {
      const { stream, description } = await captureTab(signal, () => stop("Tab audio sharing ended"));
      if (signal.aborted) return;
      log("capture.started", description);
      update({ capture: description, status: "Creating Realtime Translation session" });
      void players
        .playOriginal(stream)
        .catch(() => log("source.audio.play", "Original audio playback blocked."));
      monitorInput(stream, signal, (level) => {
        setState((previous) => ({ ...previous, level, peak: Math.max(previous.peak, level) }));
      });

      const { connectTranslation } = await import("./realtime.ts");
      signal.throwIfAborted();
      await connectTranslation(stream, language, signal, {
        onConnecting() {
          update({ status: "Connecting WebRTC", connection: "connecting", channel: "connecting" });
        },
        onConnected() {
          update({ status: "Translating tab audio", connection: "connected", channel: "open" });
          log("datachannel.open", "ok");
        },
        onClosed(failed) {
          stop(failed ? "WebRTC disconnected" : "Translation channel closed", failed);
        },
        onIceChange(ice) {
          update({ iceConnected: ice === "connected" || ice === "completed" });
        },
        onAudio(remote) {
          setState((previous) => ({ ...previous, remoteTracks: previous.remoteTracks + 1 }));
          log("remote.audio", "track received");
          void players.playTranslated(remote).catch(() => {
            if (!signal.aborted) stop("Allow audio playback and try again", true);
          });
        },
        onEvent({ type, delta }) {
          update({ lastEvent: type });
          if (type === "error") stop("Translation session failed", true);
          else if (type === "session.closed") stop("Translation session ended");
          else if (type === "session.output_transcript.delta" && typeof delta === "string") {
            setState((previous) => ({
              ...previous,
              transcript: previous.transcript + delta,
              deltas: previous.deltas + 1,
            }));
          } else if (type === "session.input_transcript.delta" && typeof delta === "string") {
            log("input", delta);
          } else if (
            type === "session.created" ||
            type === "session.updated" ||
            type === "output_audio_buffer.started"
          ) {
            log(type, "ok");
          }
        },
      });
    } catch (error) {
      if (signal.aborted) return;
      log("error", error instanceof Error ? error.message : "Could not start translation.");
      stop("Stopped after startup error", true);
    }
  }

  return { state, start, stop, mix, changeMix };
}
