import assert from "node:assert/strict";
import test from "node:test";

import { buildSessionUpdate, normalizeTargetLanguage } from "../src/session.ts";

test("normalizeTargetLanguage accepts supported codes regardless of case", () => {
  assert.equal(normalizeTargetLanguage(" ES "), "es");
  assert.equal(normalizeTargetLanguage("PT"), "pt");
  assert.equal(normalizeTargetLanguage("zh"), "zh");
});

test("normalizeTargetLanguage rejects missing or unsafe values", () => {
  assert.throws(() => normalizeTargetLanguage(""), /target language/i);
  assert.throws(() => normalizeTargetLanguage("english"), /language code/i);
  assert.throws(() => normalizeTargetLanguage("pt-br"), /supported target language/i);
  assert.throws(() => normalizeTargetLanguage("zh-hans"), /supported target language/i);
  assert.throws(() => normalizeTargetLanguage("../es"), /language code/i);
  assert.throws(() => normalizeTargetLanguage("__proto__"), /language code/i);
  assert.throws(() => normalizeTargetLanguage("constructor"), /language code/i);
});

test("buildSessionUpdate applies input transcription after session.created", () => {
  assert.deepEqual(buildSessionUpdate({ targetLanguage: " ES " }), {
    type: "session.update",
    session: {
      audio: {
        input: {
          transcription: { model: "gpt-realtime-whisper" },
          noise_reduction: null,
        },
        output: { language: "es" },
      },
    },
  });
});
