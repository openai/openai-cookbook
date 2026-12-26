import { loadEnvFiles } from "../src/server.ts";
import { createClientSecret } from "../src/session.ts";
import { checkTranslation, smokeTargetLanguage, sourceAudio } from "./translation-smoke.ts";

if (!process.argv.includes("--live")) throw new Error("Use npm run smoke for the paid test.");
loadEnvFiles();
if (!process.env.OPENAI_API_KEY) throw new Error("Set OPENAI_API_KEY for the paid test.");
if (process.env.SMOKE_PHRASE !== undefined) {
  throw new Error("Unset SMOKE_PHRASE. This test only uses the bundled recording.");
}

const targetLanguage = smokeTargetLanguage(process.env.SMOKE_TARGET_LANGUAGE);
const audio = sourceAudio();
let session: Awaited<ReturnType<typeof createClientSecret>>;
try {
  session = await createClientSecret({
    apiKey: process.env.OPENAI_API_KEY,
    targetLanguage,
    model: process.env.OPENAI_TRANSLATION_MODEL,
    inputTranscriptionModel: process.env.OPENAI_INPUT_TRANSCRIPTION_MODEL,
  });
} catch {
  throw new Error("Could not create a client secret. Check API access, target language and model settings.");
}

const url = new URL("wss://api.openai.com/v1/realtime/translations");
url.searchParams.set("model", session.model);
let socket: WebSocket;
try {
  socket = new WebSocket(url, [`openai-insecure-api-key.${session.client_secret}`, "realtime"]);
} catch {
  throw new Error("Could not open the translation socket. Check your Node.js version.");
}
const result = await checkTranslation(socket, session.session_update, audio);
console.log(JSON.stringify({ ok: true, targetLanguage: session.targetLanguage, ...result }));
