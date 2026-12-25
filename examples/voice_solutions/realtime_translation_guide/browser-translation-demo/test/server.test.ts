import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { once } from "node:events";
import { createInterface } from "node:readline";
import test from "node:test";

import { buildServer, getListenHost } from "../src/server.ts";

// Follow Vite's generated URLs so a stale entry or missing chunk fails the test.
async function asset(baseUrl: string, page: string, extension: string) {
  const html = await (await fetch(new URL(page, baseUrl))).text();
  const src = [...html.matchAll(/src="([^"]+)"/g)].find(([, path]) => path.endsWith(extension));
  assert.ok(src, `Missing ${extension} asset in ${page}`);
  return new URL(src[1], baseUrl);
}

async function withServer(
  options: Parameters<typeof buildServer>[0],
  run: (baseUrl: string) => Promise<void>,
) {
  const server = buildServer(options);
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  const { port } = (server.address() as import("node:net").AddressInfo);
  try {
    await run(`http://127.0.0.1:${port}`);
  } finally {
    server.closeAllConnections?.();
    server.close();
    await once(server, "close");
  }
}

test("the TypeScript entry point serves the compiled ESM assets", { timeout: 15_000 }, async (t) => {
  const server = spawn(process.execPath, ["src/server.ts"], {
    cwd: new URL("../", import.meta.url),
    env: { ...process.env, HOST: "127.0.0.1", PORT: "0" },
    stdio: ["ignore", "pipe", "inherit"],
  });
  t.after(() => { server.kill(); });
  const lines = createInterface({ input: server.stdout });
  const { value: line, done } = await lines[Symbol.asyncIterator]().next();
  assert.equal(done, false, "The server exited before listening");
  const url = line.match(/http:\/\/127\.0\.0\.1:[1-9]\d*$/)?.[0];
  assert.ok(url, "Expected the CLI to start a server and report its bound port");

  for (const page of ["/", "/source.html"]) {
    const response: Response = await fetch(await asset(url, page, ".js"));
    assert.equal(response.status, 200);
    assert.match(response.headers.get("content-type") ?? "", /javascript/);
    const source = await response.text();
    assert.doesNotMatch(source, /from ["'][^"']+\.ts["']/);
  }
  for (const name of ["app.ts", "source.ts", ".env", "server.ts"]) {
    assert.equal((await fetch(`${url}/${name}`)).status, 404);
  }
});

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

test("serves the source speech WAV as audio", async () => {
  await withServer({ env: { OPENAI_API_KEY: "sk-test" } }, async (baseUrl) => {
    const response = await fetch(await asset(baseUrl, "/source.html", ".wav"), { method: "HEAD" });

    assert.equal(response.status, 200);
    assert.match(response.headers.get("content-type") ?? "", /audio\/wav/);
  });
});

test("serves browser app code that connects to translation over WebRTC", async () => {
  await withServer({ env: { OPENAI_API_KEY: "sk-test" } }, async (baseUrl) => {
    const response = await fetch(await asset(baseUrl, "/", ".js"));
    const body = await response.text();

    assert.equal(response.status, 200);
    assert.match(body, /RTCPeerConnection/);
    assert.match(body, /realtime\/translations\/calls/);
    assert.doesNotMatch(body, /new WebSocket/);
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
  const requests: { url: unknown; init: RequestInit }[] = [];
  await withServer(
    {
      env: { OPENAI_API_KEY: "sk-test" },
      fetchImpl: async (url, init) => {
        assert.ok(init);
        requests.push({ url, init });
        return Response.json({
          value: "ek_test",
          expires_at: 123,
          session: { id: "sess_test" },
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
      assert.deepEqual(body, {
        client_secret: "ek_test",
        expires_at: 123,
        model: "gpt-realtime-translate",
        session: { id: "sess_test" },
        session_update: {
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
        },
        targetLanguage: "es",
      });
      assert.equal(requests.length, 1);
      assert.ok(requests[0].init.signal instanceof AbortSignal);
      assert.equal(requests[0].init.redirect, "error");
      const requestBody = JSON.parse(String(requests[0].init.body));
      assert.equal(requestBody.session.model, "gpt-realtime-translate");
      assert.equal(requestBody.session.audio.output.language, "es");
      assert.deepEqual(requestBody.session.audio.input, {
        transcription: { model: "gpt-realtime-whisper" },
        noise_reduction: null,
      });
    },
  );
});

test("rejects cross-origin and non-JSON submissions before requesting a session", async () => {
  let calls = 0;
  await withServer({
    env: { OPENAI_API_KEY: "fake" },
    fetchImpl: async () => { calls++; throw new Error("Unexpected session request"); },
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

test("serves captions and treats directories as missing files", async () => {
  await withServer({ env: {} }, async (baseUrl) => {
    for (const path of ["/%2e%2f", "/%00", "/..%2fserver.js"]) {
      assert.equal((await fetch(baseUrl + path)).status, 404);
    }
    const captions = await fetch(await asset(baseUrl, "/source.html", ".vtt"));
    assert.match(captions.headers.get("content-type") ?? "", /^text\/vtt/);
    assert.match(await captions.text(), /^WEBVTT/);
  });
});
