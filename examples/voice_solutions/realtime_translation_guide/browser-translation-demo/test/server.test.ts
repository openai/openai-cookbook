import assert from "node:assert/strict";
import { once } from "node:events";
import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import test from "node:test";

import { buildServer, getListenHost, loadEnvFiles } from "../src/server.ts";

async function withServer(
  options: Parameters<typeof buildServer>[0],
  run: (baseUrl: string) => Promise<void>,
) {
  const server = buildServer(options);
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const address = server.address();
  assert.ok(address && typeof address !== "string");
  try {
    await run(`http://127.0.0.1:${address.port}`);
  } finally {
    server.closeAllConnections?.();
    server.close();
    await once(server, "close");
  }
}

test("serves the browser app from the root route", async () => {
  await withServer({ env: { OPENAI_API_KEY: "sk-test" } }, async (baseUrl) => {
    const response = await fetch(`${baseUrl}/`);
    const body = await response.text();

    assert.equal(response.status, 200);
    assert.match(response.headers.get("content-type") ?? "", /text\/html/);
    assert.match(body, /In-browser Realtime Translation/);
    assert.match(body, /Choose tab to start translating/);
    assert.doesNotMatch(body, /Start translating</);
    assert.doesNotMatch(body, /OpenAI Developers/);
    assert.doesNotMatch(body, /class="topbar"/);
    assert.doesNotMatch(body, /Open a tab that is already playing audio/);
  });
});

test("uses localhost by default and allows the listen host to be configured", () => {
  assert.equal(getListenHost({}), "127.0.0.1");
  assert.equal(getListenHost({ HOST: "0.0.0.0" }), "0.0.0.0");
});

test("shell settings take precedence over local and parent env files", (t) => {
  const parent = mkdtempSync(path.join(tmpdir(), "translation-"));
  t.after(() => rmSync(parent, { recursive: true, force: true }));
  const demo = path.join(parent, "demo");
  mkdirSync(demo);
  writeFileSync(path.join(parent, ".env"), "OPENAI_API_KEY=parent\nPORT=5000");
  writeFileSync(path.join(demo, ".env"), 'OPENAI_API_KEY="local"\nHOST=localhost');
  const env = { HOST: "127.0.0.1" };
  loadEnvFiles(env, demo);
  assert.deepEqual(env, { HOST: "127.0.0.1", OPENAI_API_KEY: "local", PORT: "5000" });
});

test("serves the source speech WAV as audio", async () => {
  await withServer({ env: { OPENAI_API_KEY: "sk-test" } }, async (baseUrl) => {
    const response = await fetch(`${baseUrl}/source-speech.wav`, { method: "HEAD" });

    assert.equal(response.status, 200);
    assert.match(response.headers.get("content-type") ?? "", /audio\/wav/);
  });
});

test("serves browser app code that connects to translation over WebRTC", async () => {
  await withServer({ env: { OPENAI_API_KEY: "sk-test" } }, async (baseUrl) => {
    const response = await fetch(`${baseUrl}/app.js`);
    const body = await response.text();

    assert.equal(response.status, 200);
    assert.match(body, /RTCPeerConnection/);
    assert.match(body, /realtime\/translations\/calls/);
    assert.doesNotMatch(body, /new WebSocket|OPENAI_API_KEY|client_secrets|sk-test/);
  });
});

test("POST /session validates target language before calling OpenAI", async () => {
  let calls = 0;
  await withServer(
    {
      env: { OPENAI_API_KEY: "sk-test" },
      fetchImpl: async () => {
        calls += 1;
        throw new Error("fetch should not be called");
      },
    },
    async (baseUrl) => {
      const response = await fetch(`${baseUrl}/session`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ targetLanguage: "english" }),
      });
      const body = await response.json();

      assert.equal(response.status, 400);
      assert.match(body.error, /language code/i);
      assert.equal(calls, 0);
    },
  );
});

test("POST /session returns a browser-safe client secret response", async () => {
  const requests: Request[] = [];
  await withServer(
    {
      env: { OPENAI_API_KEY: "sk-test" },
      fetchImpl: async (url, init) => {
        requests.push(new Request(url, init));
        return Response.json({
          value: "ek_test",
          expires_at: 123,
          session: { id: "sess_test", private: "do not forward" },
        });
      },
    },
    async (baseUrl) => {
      const response = await fetch(`${baseUrl}/session`, {
        method: "POST",
        headers: { "Content-Type": "application/json; charset=utf-8", Origin: baseUrl },
        body: JSON.stringify({ targetLanguage: "es" }),
      });
      const body = await response.json();

      assert.equal(response.status, 200);
      assert.equal(response.headers.get("cache-control"), "no-store");
      assert.deepEqual(body, { client_secret: "ek_test" });
      assert.equal(requests.length, 1);
      const [request] = requests;
      assert.equal(request.url, "https://api.openai.com/v1/realtime/translations/client_secrets");
      assert.equal(request.method, "POST");
      assert.equal(request.headers.get("authorization"), "Bearer sk-test");
      assert.equal(request.headers.get("content-type"), "application/json");
      assert.equal(request.redirect, "error");
      assert.deepEqual(await request.json(), {
        session: {
          model: "gpt-realtime-translate",
          audio: {
            input: {
              transcription: { model: "gpt-realtime-whisper" },
              noise_reduction: null,
            },
            output: { language: "es" },
          },
        },
      });
    },
  );
});

test("rejects cross-origin and non-JSON submissions before requesting a session", async () => {
  let calls = 0;
  await withServer({
    env: { OPENAI_API_KEY: "fake" },
    fetchImpl: async () => {
      calls++;
      throw new Error("Unexpected request.");
    },
  }, async (baseUrl) => {
    for (const [type, origin, status] of [
      ["text/plain", baseUrl, 415],
      ["application/json", "https://example.org", 403],
      ["application/json", "null", 403],
    ] as const) {
      const response = await fetch(`${baseUrl}/session`, {
        method: "POST",
        headers: { "Content-Type": type, Origin: origin },
        body: JSON.stringify({ targetLanguage: "es" }),
      });
      assert.equal(response.status, status);
    }
    assert.equal(calls, 0);
  });
});

test("returns a safe error on a failed or invalid client secret response", async () => {
  for (const fetchImpl of [
    async () => new Response("private details", { status: 401 }),
    async () => Response.json({ value: "", message: "private details" }),
    async () => { throw new Error("private details"); },
  ]) {
    await withServer({ env: { OPENAI_API_KEY: "fake" }, fetchImpl }, async (baseUrl) => {
      const response = await fetch(`${baseUrl}/session`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ targetLanguage: "es" }),
      });
      assert.equal(response.status, 502);
      assert.equal(response.headers.get("cache-control"), "no-store");
      assert.doesNotMatch(await response.text(), /private details|fake/);
    });
  }
});

test("cancels the upstream session request if the browser disconnects", { timeout: 5000 }, async () => {
  const started = Promise.withResolvers<AbortSignal>();
  await withServer({
    env: { OPENAI_API_KEY: "fake" },
    fetchImpl: async (_url, init) => {
      const signal = init?.signal;
      assert.ok(signal);
      started.resolve(signal);
      await once(signal, "abort");
      throw new Error("cancelled");
    },
  }, async (baseUrl) => {
    const client = new AbortController();
    const result = fetch(`${baseUrl}/session`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ targetLanguage: "es" }),
      signal: client.signal,
    });
    const upstream = await started.promise;
    const cancelled = once(upstream, "abort");
    client.abort();
    await assert.rejects(result, { name: "AbortError" });
    await cancelled;
  });
});

test("serves captions but keeps directories, sources and configuration private", async () => {
  await withServer({ env: {} }, async (baseUrl) => {
    const privatePaths = ["/%2e%2f", "/%00", "/..%2fsrc/server.ts", "/src/session.ts", "/.env", "/app.ts", "/package.json"];
    for (const url of privatePaths) {
      assert.equal((await fetch(baseUrl + url)).status, 404);
    }
    const captions = await fetch(`${baseUrl}/source-speech.vtt`);
    assert.match(captions.headers.get("content-type") ?? "", /^text\/vtt/);
    assert.match(await captions.text(), /^WEBVTT/);
  });
});
