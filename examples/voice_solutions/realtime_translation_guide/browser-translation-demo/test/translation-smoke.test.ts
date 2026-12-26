import assert from "node:assert/strict";
import { EventEmitter } from "node:events";
import test, { type TestContext } from "node:test";
import type { RealtimeTranslationClientEvent } from "openai/resources/realtime/realtime";
import { checkTranslation, smokeTargetLanguage, sourceAudio } from "../scripts/translation-smoke.ts";
import { buildSessionUpdate } from "../src/session.ts";

const update = buildSessionUpdate({ targetLanguage: "es" });
const recording = sourceAudio();
const speech = recording.subarray(0, 48_000).toString("base64");

test("the bundled English recording requires a different target, unlike the tab picker", () => {
  assert.equal(smokeTargetLanguage(), "es");
  assert.equal(smokeTargetLanguage(" FR "), "fr");
  assert.throws(() => smokeTargetLanguage(" EN "), /non-English/);
  assert.equal(buildSessionUpdate({ targetLanguage: "en" }).session.audio.output.language, "en");
});

function start(t: TestContext) {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const sent: RealtimeTranslationClientEvent[] = [];
  const drained = Promise.withResolvers<void>();
  const socket = Object.assign(new EventEmitter(), {
    send(message: RealtimeTranslationClientEvent) { sent.push(message); },
    finish: t.mock.fn(() => drained.promise),
    close: t.mock.fn(),
  });
  const result = checkTranslation(socket, update, recording);
  const emit = (type: string, data: object = {}) => {
    socket.emit(type, { ...data, type });
    if (type === "session.closed") drained.resolve();
  };
  emit("session.created");
  assert.deepEqual(sent.slice(), [update]);
  return { socket, sent, result, emit, drained };
}

test("sends the bundled PCM once, then drains both streams through session.closed", async (t) => {
  const { sent, socket, emit, result } = start(t);
  emit("session.updated", update);
  emit("session.updated", update);
  for (let i = 0; i < 75; i++) t.mock.timers.tick(200);
  assert.equal(socket.finish.mock.callCount(), 1);
  const chunks = sent.slice(1).map((message) => {
    assert.equal(message.type, "session.input_audio_buffer.append");
    return Buffer.from(message.audio, "base64");
  });
  // 200 ms of mono PCM16 at 24 kHz, followed by the final partial chunk.
  assert.equal(chunks.length, 75);
  assert.ok(chunks.slice(0, -1).every((chunk) => chunk.length === 9_600));
  assert.equal(chunks.at(-1)?.length, 6_076);
  assert.deepEqual(Buffer.concat(chunks), recording);
  emit("session.output_audio.delta", { delta: speech });
  emit("session.output_transcript.delta", { delta: "Hola." });
  assert.equal(socket.close.mock.callCount(), 0);
  emit("session.closed");
  assert.equal((await result).captionLetters, 4);
  assert.equal(socket.close.mock.callCount(), 0);
});

for (const [label, audio, caption] of [
  ["silence", Buffer.alloc(48_000).toString("base64"), "Hola"],
  ["missing audio", null, "Hola"],
  ["missing captions", speech, null],
  ["blank captions", speech, " ... "],
  ["invalid PCM", "AQ==", "Hola"],
  ["invalid base64", `${speech}!`, "Hola"],
]) {
  test(`rejects ${label}`, async (t) => {
    const { emit, result, socket } = start(t);
    emit("session.updated", update);
    if (audio) emit("session.output_audio.delta", { delta: audio });
    if (caption) emit("session.output_transcript.delta", { delta: caption });
    for (let i = 0; i < 75; i++) t.mock.timers.tick(200);
    emit("session.closed");
    await assert.rejects(result, /Invalid translation event|Expected translated/);
    assert.equal(socket.close.mock.callCount(), 1);
  });
}

test("does not send speech before the service confirms the target", async (t) => {
  const { emit, result, sent } = start(t);
  emit("session.updated", { session: { audio: { output: { language: "fr" } } } });
  await assert.rejects(result, /target language/);
  assert.deepEqual(sent, [update]);
});

test("a deadline always fails even if some output arrived", async (t) => {
  const { emit, result, socket } = start(t);
  emit("session.updated", update);
  emit("session.output_audio.delta", { delta: speech });
  emit("session.output_transcript.delta", { delta: "Hola." });
  for (let i = 0; i < 75; i++) t.mock.timers.tick(200);
  assert.equal(socket.finish.mock.callCount(), 1);
  t.mock.timers.tick(25_000);
  await assert.rejects(result, /timed out/);
  assert.equal(socket.close.mock.callCount(), 1);
});

test("a failed SDK drain cannot pass on partial output", async (t) => {
  const { emit, result, drained } = start(t);
  emit("session.updated", update);
  emit("session.output_audio.delta", { delta: speech });
  emit("session.output_transcript.delta", { delta: "Hola." });
  for (let i = 0; i < 75; i++) t.mock.timers.tick(200);
  drained.reject(new Error("private data"));
  await assert.rejects(result, /finish translation audio/);
});

for (const type of ["error", "session.closed"]) {
  test(`stops sending after early ${type}`, async (t) => {
    const { emit, sent, result, socket } = start(t);
    emit("session.updated", update);
    emit(type, { error: { message: "private data" } });
    await assert.rejects(result, (e) => e instanceof Error && !e.message.includes("private data"));
    t.mock.timers.tick(500);
    assert.equal(sent.length, 2);
    assert.equal(socket.close.mock.callCount(), 1);
  });
}
