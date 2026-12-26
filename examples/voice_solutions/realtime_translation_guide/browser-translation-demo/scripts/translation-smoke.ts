import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import type { OpenAIRealtimeTranslationWS } from "openai/realtime/translations/ws";
import type { RealtimeTranslationServerEvent } from "openai/resources/realtime/realtime";
import { type buildSessionUpdate, normalizeTargetLanguage } from "../src/session.ts";

const CHUNK_MS = 200;
const CHUNK_BYTES = (24_000 * 2 * CHUNK_MS) / 1000; // Mono PCM16 at 24 kHz.

export function smokeTargetLanguage(value = "es") {
  const target = normalizeTargetLanguage(value);
  if (target === "en") {
    throw new Error("Choose a non-English SMOKE_TARGET_LANGUAGE for the English recording.");
  }
  return target;
}

// Only send the same English recording the source tab plays. This exact WAV
// has a 4,096-byte header followed by mono 24 kHz signed 16-bit little-endian PCM.
export function sourceAudio() {
  const wav = readFileSync(new URL("../src/public/source-speech.wav", import.meta.url));
  if (createHash("sha256").update(wav).digest("hex") !==
    "d8685e1fa550ff0af865057d1b851ce8d1b260ab62c9efa4fd9f9a90beba0bbb") {
    throw new Error("Check the bundled speech recording before sending it.");
  }
  return wav.subarray(4096);
}

function activeSamples(delta: unknown) {
  if (typeof delta !== "string") throw new Error("Expected audio data.");
  const pcm = Buffer.from(delta, "base64");
  if (!pcm.length || pcm.length % 2 || pcm.toString("base64") !== delta) {
    throw new Error("Expected base64 PCM16.");
  }
  let count = 0;
  for (let i = 0; i < pcm.length; i += 2) {
    if (Math.abs(pcm.readInt16LE(i)) > 500) count++;
  }
  return count;
}

interface TranslationConnection extends Pick<OpenAIRealtimeTranslationWS, "send" | "finish" | "close"> {
  on(type: "error", handler: () => void): void;
  on<Type extends Exclude<RealtimeTranslationServerEvent["type"], "error">>(
    type: Type,
    handler: (event: Extract<RealtimeTranslationServerEvent, { type: Type }>) => void,
  ): void;
}

export function checkTranslation(
  connection: TranslationConnection,
  update: ReturnType<typeof buildSessionUpdate>,
  audio: Buffer,
) {
  return new Promise<{ activeSamples: number; captionLetters: number }>((resolve, reject) => {
    let phase: "creating" | "configuring" | "sending" | "draining" | "done" = "creating";
    let timer: NodeJS.Timeout | undefined;
    let offset = 0;
    let voiced = 0;
    let letters = 0;
    const deadline = setTimeout(() => finish("Translation timed out."), 40_000);

    function finish(error?: string) {
      if (phase === "done") return;
      phase = "done";
      clearTimeout(deadline);
      clearTimeout(timer);
      if (error) {
        connection.close();
        reject(new Error(error));
      } else {
        resolve({ activeSamples: voiced, captionLetters: letters });
      }
    }

    async function sendChunk() {
      try {
        const chunk = audio.subarray(offset, offset + CHUNK_BYTES);
        if (!chunk.length) {
          phase = "draining";
          // The SDK sends session.close and waits for trailing output and session.closed.
          await connection.finish({ timeoutMs: 20_000 });
          if (voiced < 2400 || letters < 3) finish("Expected translated speech and captions.");
          else finish();
          return;
        }
        connection.send({ type: "session.input_audio_buffer.append", audio: chunk.toString("base64") });
        offset += chunk.length;
        timer = setTimeout(sendChunk, CHUNK_MS);
      } catch {
        finish("Could not send or finish translation audio.");
      }
    }

    connection.on("error", () => finish("Translation connection or service error."));
    connection.on("session.closed", () => {
      if (phase !== "draining") finish("Translation ended before the recording was sent.");
    });
    connection.on("session.created", () => {
      if (phase !== "creating") return;
      phase = "configuring";
      try {
        connection.send(update);
      } catch {
        finish("Could not configure translation.");
      }
    });
    connection.on("session.updated", ({ session }) => {
      if (phase !== "configuring") return;
      if (session.audio.output?.language !== update.session.audio.output.language) {
        finish("The translation session did not confirm the target language.");
        return;
      }
      phase = "sending";
      void sendChunk();
    });
    connection.on("session.output_audio.delta", ({ delta }) => {
      if (phase !== "sending" && phase !== "draining") return;
      try {
        voiced += activeSamples(delta);
      } catch {
        finish("Invalid translation event.");
      }
    });
    connection.on("session.output_transcript.delta", ({ delta }) => {
      if (phase === "sending" || phase === "draining") letters += delta.match(/\p{L}/gu)?.length ?? 0;
    });
  });
}
