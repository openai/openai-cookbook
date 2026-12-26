import { OpenAIRealtimeWebRTC } from "openai/realtime/webrtc";
import { useCallback, useEffect, useRef, useState } from "react";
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
  const [mix, setMix] = useState(85);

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

  useEffect(() => () => stop(), [stop]);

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
    window.addEventListener("pagehide", () => stop(), { signal });
    players.setMix(mix);

    // Keep updates local to this run so late results can't overwrite a new session.
    let current = { ...initial, running: true, status: "Pick a browser tab with audio", capture: "Starting" };
    setState(current);
    function update(changes: Partial<TranslationState>) {
      if (signal.aborted) return;
      current = { ...current, ...changes };
      setState(current);
    }

    function log(type: string, detail: string) {
      update({ log: `${current.log}[${new Date().toLocaleTimeString()}] ${type}: ${detail}\n` });
    }

    function onEvent({ type, delta }: { type: string; delta?: unknown }) {
      if (type === "session.output_transcript.delta" && typeof delta === "string") {
        update({ lastEvent: type, transcript: current.transcript + delta, deltas: current.deltas + 1 });
        return;
      }
      update({ lastEvent: type });
      if (type === "error") stop("Translation session failed", true);
      else if (type === "session.closed") stop("Translation session ended");
      else if (type === "session.input_transcript.delta" && typeof delta === "string") log("input", delta);
      else if (["session.created", "session.updated", "output_audio_buffer.started"].includes(type))
        log(type, "ok");
    }

    try {
      const { stream, description } = await captureTab(signal, () => stop("Tab audio sharing ended"));
      if (signal.aborted) return;
      log("capture.started", description);
      update({ capture: description, status: "Creating Realtime Translation session" });
      void players
        .playOriginal(stream)
        .catch(() => log("source.audio.play", "Original audio playback blocked."));
      monitorInput(stream, signal, (level) => update({ level, peak: Math.max(current.peak, level) }));

      const { createTranslationClient, connectTranslation } = await import("./realtime.ts");
      signal.throwIfAborted();
      const client = await createTranslationClient(language, signal);
      signal.throwIfAborted();

      const connection = new OpenAIRealtimeWebRTC();
      signal.addEventListener("abort", () => connection.close(), { once: true });
      const peer = connection.peerConnection;
      for (const track of stream.getAudioTracks()) peer.addTrack(track, stream);
      peer.addEventListener(
        "iceconnectionstatechange",
        () => {
          update({ iceConnected: ["connected", "completed"].includes(peer.iceConnectionState) });
        },
        { signal },
      );
      peer.addEventListener(
        "track",
        ({ streams, track }) => {
          track.addEventListener("ended", () => stop("Translated audio ended", true), { signal });
          update({ remoteTracks: current.remoteTracks + 1 });
          log("remote.audio", "track received");
          void players.playTranslated(streams[0] ?? new MediaStream([track])).catch(() => {
            if (!signal.aborted) stop("Allow audio playback and try again", true);
          });
        },
        { signal },
      );
      connection.onEvent(onEvent);
      update({ status: "Connecting WebRTC", connection: "connecting", channel: "connecting" });
      await connectTranslation(connection, client, signal);
      if (signal.aborted) return;
      update({ status: "Translating tab audio", connection: "connected", channel: "open" });
      log("datachannel.open", "ok");
      connection.onConnectionEvent((event) => {
        if (event.type !== "closed" || signal.aborted) return;
        const failed = event.reason === "failed";
        stop(failed ? "WebRTC disconnected" : "Translation channel closed", failed);
      });
    } catch (error) {
      if (signal.aborted) return;
      log("error", error instanceof Error ? error.message : "Could not start translation.");
      stop("Stopped after startup error", true);
    }
  }

  return { state, start, stop, mix, changeMix };
}
