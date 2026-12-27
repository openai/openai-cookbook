import { globalAgent } from "node:https";
import { OpenAIRealtimeTranslationWS } from "openai/realtime/translations/ws";
import { loadEnvFiles } from "../src/server.ts";
import { buildSessionUpdate, createClient, DEFAULT_TRANSLATION_MODEL } from "../src/session.ts";
import { checkTranslation, smokeTargetLanguage, sourceAudio } from "./translation-smoke.ts";

if (!process.argv.includes("--live")) throw new Error("Use npm run smoke for the paid test.");
loadEnvFiles();
if (!process.env.OPENAI_API_KEY) throw new Error("Set OPENAI_API_KEY for the paid test.");
if (process.env.SMOKE_PHRASE !== undefined) {
  throw new Error("Unset SMOKE_PHRASE. This test only uses the bundled recording.");
}

const targetLanguage = smokeTargetLanguage(process.env.SMOKE_TARGET_LANGUAGE);
const audio = sourceAudio();
const update = buildSessionUpdate({
  targetLanguage,
  inputTranscriptionModel: process.env.OPENAI_INPUT_TRANSCRIPTION_MODEL,
});

const client = createClient(process.env.OPENAI_API_KEY);
const connection = await OpenAIRealtimeTranslationWS.create(client, {
  model: process.env.OPENAI_TRANSLATION_MODEL || DEFAULT_TRANSLATION_MODEL,
  // Honor Node’s proxy settings when the runtime uses an HTTPS proxy.
  options: { agent: globalAgent },
}).catch(() => {
  throw new Error("Could not open the translation WebSocket.");
});
const result = await checkTranslation(connection, update, audio);
console.log(JSON.stringify({ ok: true, targetLanguage, ...result }));
