import OpenAI from "openai";
import { OpenAIRealtimeTranslationWS, type RealtimeTranslationEvent } from "openai/realtime/translations/ws";
import type {
  RealtimeTranslationClientEvent,
  RealtimeTranslationServerEvent,
  RealtimeTranslationSessionUpdateEvent,
} from "openai/resources/realtime/realtime";
import type { TranslationDirection } from "./room.ts";
import {
  realtimeAudioToTwilioMedia,
  twilioMediaToRealtimeAudio,
} from "./audio.ts";
import { logSafely, type Logger } from "./logging.ts";

export const DEFAULT_TRANSLATION_MODEL = "gpt-realtime-translate";
export const DEFAULT_INPUT_TRANSCRIPTION_MODEL = "gpt-realtime-whisper";

const INPUT_TRANSCRIPT_EVENTS = new Set([
  "conversation.item.input_audio_transcription.delta",
  "conversation.item.input_audio_transcription.completed",
  "session.input_transcript.delta",
  "session.input_transcript.completed",
  "session.input_transcript.done",
]);

const OUTPUT_TRANSCRIPT_EVENTS = new Set([
  "session.output_transcript.delta",
  "session.output_transcript.completed",
  "session.output_transcript.done",
  "response.output_audio_transcript.delta",
  "response.output_audio_transcript.done",
]);

export function buildSessionUpdate(targetLanguage: string): RealtimeTranslationSessionUpdateEvent {
  return {
    type: "session.update",
    session: {
      audio: {
        input: {
          transcription: { model: DEFAULT_INPUT_TRANSCRIPTION_MODEL },
          noise_reduction: { type: "near_field" },
        },
        output: { language: targetLanguage },
      },
    },
  };
}

export function createRealtimeTranslationBridge({
  apiKey,
  model = DEFAULT_TRANSLATION_MODEL,
  sourceLabel,
  target,
  targetLanguage,
  onFailure,
  logger = console,
}: TranslationDirection & { apiKey?: string; model?: string; logger?: Logger }) {
  if (!apiKey) throw new Error("OPENAI_API_KEY is required.");
  if (!targetLanguage) throw new Error("targetLanguage is required.");

  const client = new OpenAI({ apiKey });
  // The SDK opens asynchronously. Send session.update before the first audio frame.
  const pending: RealtimeTranslationClientEvent[] = [buildSessionUpdate(targetLanguage)];
  let connection: OpenAIRealtimeTranslationWS | undefined;
  let ready = false;
  let closed = false;

  function close() {
    if (closed) return;
    closed = true;
    pending.length = 0;
    try {
      connection?.close();
    } catch (error) {
      logSafely(logger, "warn", "[translation] cleanup failed", error);
    }
  }

  function fail(error: unknown) {
    // The SDK can report both an error and a socket close for one disconnect.
    if (closed) return;
    close();
    onFailure(error);
  }

  function send(event: RealtimeTranslationClientEvent) {
    if (closed) return;
    if (!connection || !ready) {
      pending.push(event);
      return;
    }
    try {
      connection.send(event);
    } catch (error) {
      fail(error);
    }
  }

  async function connect() {
    const session = await OpenAIRealtimeTranslationWS.create(client, {
      model,
      options: { handshakeTimeout: 10_000 },
    });
    session.on("error", fail);
    // The Twilio caller may have left while the SDK was resolving credentials.
    if (closed) {
      session.close();
      return;
    }
    connection = session;
    session.socket.once("close", () => fail(new Error("Translation session closed.")));
    session.on("event", (event) => {
      if (closed) return;
      if (event.type === "session.output_audio.delta" && typeof event.delta === "string") {
        target.sendTwilioMedia(realtimeAudioToTwilioMedia(event.delta));
        return;
      }
      logTranscriptEvent(event, sourceLabel, targetLanguage, logger);
    });

    session.socket.once("open", () => {
      if (closed) return;
      ready = true;
      for (const event of pending) send(event);
      pending.length = 0;
    });
  }

  // Return a closeable bridge immediately so pairing and hangup stay synchronous.
  void connect().catch(fail);
  return {
    sendTwilioMedia(payload: string) {
      if (closed || !payload) return;
      send({
        type: "session.input_audio_buffer.append",
        audio: twilioMediaToRealtimeAudio(payload),
      });
    },
    close,
  };
}

function transcriptDirection(eventType: string) {
  if (INPUT_TRANSCRIPT_EVENTS.has(eventType)) {
    return "input";
  }
  if (OUTPUT_TRANSCRIPT_EVENTS.has(eventType)) {
    return "output";
  }
  return null;
}

// The SDK also delivers older transcript aliases through its generic event listener.
function logTranscriptEvent(
  event: RealtimeTranslationServerEvent | RealtimeTranslationEvent,
  sourceLabel: string,
  targetLanguage: string,
  logger: Logger,
) {
  const direction = transcriptDirection(event.type);
  if (!direction) return;
  let text: string | undefined;
  if ("delta" in event && typeof event.delta === "string") text = event.delta;
  else if ("transcript" in event && typeof event.transcript === "string") text = event.transcript;
  else if ("text" in event && typeof event.text === "string") text = event.text;
  if (!text) return;

  logSafely(
    logger,
    "info",
    "[translation-transcript] " +
      JSON.stringify({
        callSid: sourceLabel,
        direction,
        phase: transcriptPhase(event.type),
        targetLanguage,
        eventType: event.type,
        itemId: "item_id" in event ? event.item_id : undefined,
        responseId: "response_id" in event ? event.response_id : undefined,
        text,
      }),
  );
}

function transcriptPhase(eventType: string) {
  if (eventType.endsWith(".delta")) {
    return "delta";
  }
  if (eventType.endsWith(".completed")) {
    return "completed";
  }
  if (eventType.endsWith(".done")) {
    return "done";
  }
  return "unknown";
}
