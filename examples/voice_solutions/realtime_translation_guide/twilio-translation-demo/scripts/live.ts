// Run explicitly with npm run test:live. Only the translation sessions leave this machine.
import assert from "node:assert/strict";
import { createHash, createHmac, randomBytes } from "node:crypto";
import { once } from "node:events";
import { readFile } from "node:fs/promises";
import { setTimeout as pause } from "node:timers/promises";
import WebSocket from "ws";
import { mulawBase64ToPcm16, realtimeAudioToTwilioMedia } from "../src/audio.ts";
import { buildApp } from "../src/server.ts";

assert(process.argv.includes("--live"), "Use npm run test:live to opt into paid translation.");
assert(process.env.OPENAI_API_KEY, "Export OPENAI_API_KEY for this paid translation test.");
const fixture = new URL(
  "../../../../audio/duplex_voice_agent_evaluation/walk_harness/data/audio/restaurant_003.wav",
  import.meta.url,
);
const wav = await readFile(fixture);
// Only send this synthetic, mono 24 kHz PCM16 recording with a 44-byte header.
assert.equal(
  createHash("sha256").update(wav).digest("hex"),
  "3baf716bbb15e31a7785cbb1af9b20afb1b701af62abbec873d60dd0dc308d70",
  "The bundled speech fixture changed. Inspect it before sending any audio.",
);
const speech = Buffer.from(
  realtimeAudioToTwilioMedia(wav.subarray(44).toString("base64")),
  "base64",
);
const token = randomBytes(32).toString("hex");
const origin = "https://voice.example.invalid";
const sockets: WebSocket[] = [];
let failed = false;
const replies = new Map();
const prefix = "[translation-transcript] ";
const app = buildApp(
  {
    OPENAI_API_KEY: process.env.OPENAI_API_KEY,
    PUBLIC_URL: origin,
    TWILIO_AUTH_TOKEN: token,
    MAX_ACTIVE_CALLERS: "2",
  },
  {
    error() {
      failed = true;
    },
    info(line) {
      if (!line.startsWith(prefix)) return;
      const { callSid, direction, targetLanguage, text } = JSON.parse(
        line.slice(prefix.length),
      );
      if (direction !== "output") return;
      const key = `${callSid}:${targetLanguage}`;
      replies.set(key, (replies.get(key) ?? "") + text);
    },
  },
);

function signature(url: string, params: Record<string, string> = {}) {
  const data = Object.keys(params)
    .sort()
    .map((key) => key + params[key])
    .join("");
  return createHmac("sha1", token)
    .update(url + data)
    .digest("base64");
}

async function post(path: string, params: Record<string, string>) {
  const result = await app.inject({
    method: "POST",
    url: path,
    headers: {
      "content-type": "application/x-www-form-urlencoded",
      "x-twilio-signature": signature(origin + path, params),
    },
    payload: new URLSearchParams(params).toString(),
  });
  assert.equal(result.statusCode, 200);
  return result.body;
}

async function connect(address: string, id: number, name: string, language: string) {
  const params = { From: `+1202555010${id}`, CallSid: `CA${id}` };
  const menu = await post("/incoming-call", params);
  const action = menu.match(/<Gather [^>]*action="([^"]+)"/)?.[1];
  assert.equal(action, "/choose-language?attempt=1");
  const xml = await post(action, { ...params, SpeechResult: name });
  const stream = xml.match(/<Stream url="([^"]+)"/)?.[1];
  assert.equal(stream, "wss://voice.example.invalid/media-stream");
  const customParameters = Object.fromEntries(
    Array.from(
      xml.matchAll(/<Parameter name="([^"]+)" value="([^"]+)"/g),
      ([, key, value]) => [key, value],
    ),
  );
  assert.equal(customParameters.callSid, params.CallSid);
  assert.equal(customParameters.language, language);

  const socket = new WebSocket(`${address.replace("http:", "ws:")}/media-stream`, {
    headers: { "x-twilio-signature": signature(stream) },
  });
  sockets.push(socket);
  const streamSid = `MZ${id}`;
  const caller = { socket, streamSid, voiced: 0 };
  socket.on("message", (raw) => {
    const message = JSON.parse(raw.toString());
    assert.equal(message.streamSid, streamSid);
    assert.equal(message.event, "media");
    const samples = mulawBase64ToPcm16(message.media.payload);
    for (const sample of samples) {
      if (Math.abs(sample) > 500) caller.voiced++;
    }
  });
  socket.on("error", () => {
    failed = true;
  });
  await once(socket, "open");
  const start = { callSid: params.CallSid, streamSid, customParameters };
  socket.send(JSON.stringify({ event: "start", start }));
  return caller;
}

const deadline = setTimeout(() => {
  console.error("Translation timed out.");
  process.exit(1);
}, 30_000);
try {
  const address = await app.listen({ host: "127.0.0.1", port: 0 });
  const a = await connect(address, 1, "Spanish", "es");
  const b = await connect(address, 2, "French", "fr");
  const translated = () =>
    /\b(para|mesa|dos|reservar|agosto|personas)\b/i.test(replies.get("CA2:es") ?? "") &&
    /\b(pour|deux|personnes|heures|vous)\b/i.test(replies.get("CA1:fr") ?? "");
  // Send 20 ms frames, then silence to let the interpreters finish.
  for (let i = 0; i < speech.length + 8 * 8000; i += 160) {
    const frame = Buffer.alloc(160, 0xff);
    if (i < speech.length) speech.copy(frame, 0, i, i + 160);
    for (const { socket, streamSid } of [a, b]) {
      assert.equal(socket.readyState, WebSocket.OPEN);
      socket.send(
        JSON.stringify({
          event: "media",
          streamSid,
          media: { payload: frame.toString("base64") },
        }),
      );
    }
    await pause(20);
    assert(!failed, "Translation session failed.");
    if (i >= speech.length && a.voiced > 800 && b.voiced > 800 && translated()) break;
  }
  assert(a.voiced > 800 && b.voiced > 800, "Expected speech on both streams.");
  assert(translated(), "Check the Spanish and French output transcripts.");
  const closed = once(b.socket, "close");
  a.socket.send(JSON.stringify({ event: "stop", streamSid: a.streamSid }));
  await closed;
  const status = await app.inject({ method: "GET", url: "/status" });
  assert.deepEqual(status.json(), { activeCallers: 0, activePairs: 0, waiting: 0 });
  console.log("Both callers received audio and the room is empty.");
} finally {
  for (const socket of sockets) socket.terminate();
  await app.close();
  deadline.unref();
}
