import assert from "node:assert/strict";
import { once } from "node:events";
import { after, before, describe, test } from "node:test";
import { type Browser, chromium, type Page } from "playwright-core";
import { buildServer } from "../src/server.ts";

describe("browser translation without external requests", { timeout: 45_000 }, () => {
  let sessions = 0;
  const success = () => Response.json({ value: "ek_test" });
  let respond = async () => success();
  const pending = Promise.withResolvers<void>();
  const session = Promise.withResolvers<Response>();
  const server = buildServer({
    env: { OPENAI_API_KEY: "server-only" },
    fetchImpl: async () => {
      sessions++;
      return respond();
    },
  });
  let browser: Browser;
  let page: Page;
  let origin: string;
  let capture: Awaited<ReturnType<typeof mockPicker>>;
  const errors: string[] = [];

  before(async () => {
    server.listen(0, "127.0.0.1");
    await once(server, "listening");
    const address = server.address();
    assert.ok(address && typeof address !== "string");
    origin = `http://127.0.0.1:${address.port}`;
    // A fake device grant lets headless Chromium gather loopback ICE candidates.
    browser = await chromium.launch({
      args: ["--use-fake-device-for-media-stream", "--allow-loopback-in-peer-connection"],
      timeout: 10_000,
    });
    const context = await browser.newContext({ permissions: ["microphone"] });
    context.setDefaultTimeout(8000);
    context.on("weberror", (event) => errors.push(event.error().message));
    await context.route("**/*", (route) => {
      if (new URL(route.request().url()).origin === origin) return route.continue();
      errors.push("Unexpected external request");
      return route.abort();
    });

    page = await context.newPage();
    await page.goto(origin);
    assert.equal(await page.inputValue("#targetLanguage"), "es");
    assert.equal(await page.innerText("#mixValue"), "85% translated");
    assert.ok(await page.locator("#startButton").evaluate((el) => el.scrollWidth <= el.clientWidth));
    capture = await mockPicker();
  });

  after(async () => {
    session.resolve(success());
    server.close();
    server.closeAllConnections();
    await browser?.close();
  });

  test("plays the bundled English recording with captions", async (t) => {
    const sample = await page.context().newPage();
    t.after(() => sample.close());
    await sample.goto(`${origin}/source.html`);
    await sample.click("#playButton");
    await sample.waitForFunction(() => {
      const audio = document.querySelector<HTMLAudioElement>("#sourceAudio");
      return audio?.loop && audio.currentTime > 0 && document.querySelector("#caption")?.textContent;
    });
    await sample.click("#stopSourceButton");
    assert.ok(await sample.evaluate(() => document.querySelector<HTMLAudioElement>("#sourceAudio")?.paused));
    assert.deepEqual(errors, []);
  });

  const start = () => page.click("#startButton");
  const stop = () => page.click("#stopButton");
  function mockPicker() {
    return page.evaluateHandle(() => {
      // Simulate the picker with a local recording. Never request a real screen or microphone.
      const recording = new Audio("/source-speech.wav");
      recording.loop = true;
      const context = new AudioContext();
      const source = context.createMediaStreamDestination();
      context.createMediaElementSource(recording).connect(source);
      const tracks: MediaStreamTrack[] = [];
      const players: HTMLAudioElement[] = [];
      window.Audio = class extends Audio {
        constructor() {
          super();
          players.push(this);
        }
      };
      let picker: PromiseWithResolvers<MediaStream>;
      navigator.mediaDevices.getDisplayMedia = () => {
        picker = Promise.withResolvers<MediaStream>();
        return picker.promise;
      };
      return {
        tracks,
        players,
        deny() { picker.reject(new DOMException("Permission denied", "NotAllowedError")); },
        async choose(audio = true) {
          const stream = document.createElement("canvas").captureStream();
          if (audio) {
            await context.resume();
            await recording.play();
            stream.addTrack(source.stream.getAudioTracks()[0].clone());
          }
          tracks.push(...stream.getTracks());
          picker.resolve(stream);
        },
      };
    });
  }

  const released = async (status: string) => {
    await page.waitForFunction(
      (expected) => document.querySelector("#statusText")?.textContent === expected,
      status,
    );
    assert.ok(await page.isEnabled("#startButton"));
    assert.ok(await page.isEnabled("#targetLanguage"));
    assert.ok(await page.isDisabled("#stopButton"));
    assert.ok(await capture.evaluate(({ tracks }) => tracks.every((track) => track.readyState === "ended")));
    assert.ok(await capture.evaluate(({ players }) => players.every((p) => p.paused && !p.srcObject)));
    assert.deepEqual(errors, []);
  };

  test("denied, video-only and cancelled selections never create a session", async () => {
    await start();
    await capture.evaluate((c) => c.deny());
    await released("Stopped after startup error");
    assert.match(await page.innerText("#eventLog"), /Permission denied/);
    await start();
    await capture.evaluate((c) => c.choose(false));
    await released("Stopped after startup error");
    assert.match(await page.innerText("#eventLog"), /No tab audio/);
    await start();
    await stop();
    await capture.evaluate((c) => c.choose());
    await released("Stopped");
    assert.equal(sessions, 0);
  });

  test("Stop cancels session setup and a failed retry releases capture", async (t) => {
    t.after(() => {
      respond = async () => success();
    });
    respond = () => {
      pending.resolve();
      return session.promise;
    };
    await start();
    await capture.evaluate((c) => c.choose());
    await pending.promise;
    const cancelled = page.waitForEvent("requestfailed", {
      predicate: (request) => request.url() === `${origin}/session`,
    });
    await stop();
    await cancelled;
    session.resolve(success());
    await released("Stopped");
    respond = async () => new Response("private details", { status: 401 });
    await start();
    await capture.evaluate((c) => c.choose());
    await released("Stopped after startup error");
    assert.match(await page.innerText("#eventLog"), /Could not create a translation session/);
    assert.doesNotMatch(await page.innerText("body"), /private details|server-only/);
  });

  const calls = "https://api.openai.com/v1/realtime/translations/calls";
  test("leaving during negotiation cancels the SDK request and releases capture", async () => {
    const pendingOffer = page.waitForRequest(calls);
    const resume = Promise.withResolvers<void>();
    await page.route(calls, async (route) => {
      await resume.promise;
      await route.abort();
    }, { times: 1 });
    await page.selectOption("#targetLanguage", "fr");
    const sessionRequest = page.waitForRequest(`${origin}/session`);
    await start();
    await capture.evaluate((c) => c.choose());
    assert.deepEqual((await sessionRequest).postDataJSON(), { targetLanguage: "fr" });
    await pendingOffer;
    assert.ok(await page.isDisabled("#targetLanguage"));
    const cancelled = page.waitForEvent("requestfailed", {
      predicate: (request) => request.url() === calls,
    });
    try {
      await page.evaluate(() => window.dispatchEvent(new PageTransitionEvent("pagehide")));
      await cancelled;
      await released("Stopped");
    } finally {
      resume.resolve();
    }
    await page.selectOption("#targetLanguage", "es");
  });

  test("a rejected WebRTC offer releases both players and capture", async () => {
    await page.route(calls, (route) => route.fulfill({ status: 403 }), { times: 1 });
    await start();
    await capture.evaluate((c) => c.choose());
    await released("Stopped after startup error");
    assert.match(await page.innerText("#eventLog"), /Translation call failed .*403/);
  });

  test("exchanges audio and captions with a local WebRTC peer", async () => {
    const offer = page.waitForRequest(calls);
    await page.route(calls, async (route) => {
      const sdp = await page.evaluate(async (offerSdp) => {
        const peer = new RTCPeerConnection();
        peer.ontrack = ({ track }) => peer.addTrack(track);
        peer.ondatachannel = ({ channel }) => {
          channel.send(JSON.stringify({ type: "session.output_transcript.delta", delta: "Hola." }));
        };
        await peer.setRemoteDescription({ type: "offer", sdp: offerSdp });
        const gathered = Promise.withResolvers<void>();
        peer.onicecandidate = ({ candidate }) => { if (!candidate) gathered.resolve(); };
        await peer.setLocalDescription(await peer.createAnswer());
        await gathered.promise;
        return peer.localDescription?.sdp;
      }, route.request().postData() ?? "");
      await route.fulfill({ contentType: "application/sdp", body: sdp });
    });
    await start();
    await capture.evaluate((c) => c.choose());
    const request = await offer;
    assert.equal(request.headers().authorization, "Bearer ek_test");
    assert.equal(request.headers()["content-type"], "application/sdp");
    // The translation endpoint's CORS preflight rejects SDK telemetry headers.
    assert.ok(!Object.keys(request.headers()).some((name) => name.startsWith("x-stainless-")));
    assert.match(request.postData() ?? "", /m=audio/);
    assert.doesNotMatch(request.postData() ?? "", /m=video/);
    await page.getByText("Hola.", { exact: true }).waitFor();
    await page.waitForFunction(() => Number(document.querySelector("#peakInputLevel")?.textContent) > 0);
    await page.waitForFunction(({ players }) => {
      const remote = players.at(-1);
      return remote && !remote.paused && remote.currentTime > 0;
    }, capture);
    assert.equal(await page.innerText("#statusText"), "Translating tab audio");
    assert.equal(await page.innerText("#outputAudioDeltas"), "1");
    const volumes = () => capture.evaluate(({ players }) => players.slice(-2).map((p) => p.volume));
    assert.deepEqual(await volumes(), [0.15, 0.85]);
    await page.press("#audioMix", "Home");
    assert.deepEqual(await volumes(), [1, 0]);
    await capture.evaluate(({ tracks }) => {
      const audio = tracks.findLast((track) => track.kind === "audio");
      audio?.dispatchEvent(new Event("ended"));
    });
    await released("Tab audio sharing ended");
  });
});
