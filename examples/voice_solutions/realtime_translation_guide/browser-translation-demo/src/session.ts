import OpenAI from "openai";
import type { RealtimeTranslationSessionUpdateEvent } from "openai/resources/realtime/realtime";
import { languages } from "./public/languages.ts";

export const DEFAULT_TRANSLATION_MODEL = "gpt-realtime-translate";
export const DEFAULT_INPUT_TRANSCRIPTION_MODEL = "gpt-realtime-whisper";

const LANGUAGE_TAG_PATTERN = /^[a-z]{2,3}(?:-[a-z0-9]{2,8}){0,2}$/;

export function normalizeTargetLanguage(targetLanguage: unknown) {
  if (typeof targetLanguage !== "string" || !targetLanguage.trim()) {
    throw new Error("A target language code is required.");
  }

  const normalized = targetLanguage.trim().toLowerCase();
  if (!LANGUAGE_TAG_PATTERN.test(normalized)) {
    throw new Error("Use a compact supported target language code such as es, fr, pt, or zh.");
  }
  if (!Object.hasOwn(languages, normalized)) {
    throw new Error(`Use a supported target language code: ${Object.keys(languages).join(", ")}.`);
  }

  return normalized;
}

interface TranslationOptions {
  targetLanguage: string;
  inputTranscriptionModel?: string;
}

export function buildSessionUpdate({
  targetLanguage,
  inputTranscriptionModel = DEFAULT_INPUT_TRANSCRIPTION_MODEL,
}: TranslationOptions) {
  return {
    type: "session.update",
    session: {
      audio: {
        input: {
          transcription: { model: inputTranscriptionModel },
          noise_reduction: null,
        },
        output: { language: normalizeTargetLanguage(targetLanguage) },
      },
    },
  } satisfies RealtimeTranslationSessionUpdateEvent;
}

export function createClient(apiKey: string, fetchImpl = fetch) {
  return new OpenAI({
    apiKey,
    baseURL: "https://api.openai.com/v1",
    fetch: fetchImpl,
    fetchOptions: { redirect: "error" },
    maxRetries: 0,
    logLevel: "off",
  });
}

export async function createClientSecret({
  apiKey,
  model = DEFAULT_TRANSLATION_MODEL,
  fetchImpl = fetch,
  signal,
  ...options
}: TranslationOptions & {
  apiKey: string;
  model?: string;
  fetchImpl?: typeof fetch;
  signal?: AbortSignal;
}) {
  const update = buildSessionUpdate(options);
  const client = createClient(apiKey, fetchImpl);
  const deadline = AbortSignal.timeout(15_000);
  const { value } = await client.realtime.translations.clientSecrets.create(
    { session: { model, ...update.session } },
    { signal: signal ? AbortSignal.any([signal, deadline]) : deadline },
  );
  if (typeof value !== "string" || !value.trim()) {
    throw new Error("OpenAI did not return a client secret value.");
  }

  return { client_secret: value };
}
