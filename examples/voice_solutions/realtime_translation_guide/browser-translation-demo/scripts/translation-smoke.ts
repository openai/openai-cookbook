import { createHash } from "node:crypto";
import { readFileSync } from "node:fs";
import type {
  RealtimeTranslationClientEvent,
  RealtimeTranslationServerEvent,
} from "openai/resources/realtime/realtime";
import { PCM16_200MS_CHUNK_BYTES } from "../src/public/audio-chunks.ts";
import { type buildSessionUpdate, normalizeTargetLanguage } from "../src/session.ts";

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

export function checkTranslation(
  socket: Pick<WebSocket, "addEventListener" | "send" | "close">,
  update: ReturnType<typeof buildSessionUpdate>,
  audio: Buffer,
) {
  const send = (event: RealtimeTranslationClientEvent) => socket.send(JSON.stringify(event));

  return new Promise<{ activeSamples: number; captionLetters: number }>((resolve, reject) => {
    let phase = "creating";
    let offset = 0;
    let timer: NodeJS.Timeout | undefined;
    let voiced = 0;
    let letters = 0;
    const deadline = setTimeout(() => finish("Translation timed out."), 40_000);

    function finish(error?: string) {
      if (phase === "done") return;
      phase = "done";
      clearTimeout(deadline);
      clearTimeout(timer);
      socket.close();
      if (error) reject(new Error(error));
      else resolve({ activeSamples: voiced, captionLetters: letters });
    }

    function sendChunk() {
      try {
        const chunk = audio.subarray(offset, offset + PCM16_200MS_CHUNK_BYTES);
        if (!chunk.length) {
          phase = "draining";
          send({ type: "session.close" });
          return;
        }
        send({
          type: "session.input_audio_buffer.append",
          audio: chunk.toString("base64"),
        });
        offset += chunk.length;
        timer = setTimeout(sendChunk, 200);
      } catch {
        finish("Could not send translation audio.");
      }
    }

    socket.addEventListener("error", () => finish("Translation connection failed."));
    socket.addEventListener("close", () => finish("Translation connection closed early."));
    socket.addEventListener("message", ({ data }) => {
      if (phase === "done") return;
      try {
        const event: RealtimeTranslationServerEvent = JSON.parse(data);
        if (event.type === "error") {
          finish("The translation service reported an error.");
        } else if (event.type === "session.created" && phase === "creating") {
          phase = "configuring";
          send(update);
        } else if (event.type === "session.updated" && phase === "configuring") {
          if (event.session?.audio?.output?.language !== update.session.audio.output.language) {
            finish("The translation session did not confirm the target language.");
            return;
          }
          phase = "sending";
          sendChunk();
        } else if (event.type === "session.closed") {
          if (phase !== "draining") finish("Translation ended before the recording was sent.");
          // Check for sustained signal and text, not translation quality.
          else if (voiced < 2400 || letters < 3) finish("Expected translated speech and captions.");
          else finish();
        } else if (phase === "sending" || phase === "draining") {
          if (event.type === "session.output_audio.delta") {
            voiced += activeSamples(event.delta);
          } else if (event.type === "session.output_transcript.delta" && typeof event.delta === "string") {
            letters += event.delta.match(/\p{L}/gu)?.length ?? 0;
          }
        }
      } catch {
        finish("Invalid translation event.");
      }
    });
  });
}
