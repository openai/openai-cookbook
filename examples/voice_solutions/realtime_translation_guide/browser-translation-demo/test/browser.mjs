import assert from "node:assert/strict";
import { once } from "node:events";
import test from "node:test";
import { chromium } from "playwright-core";
import { buildServer } from "../src/server.js";

test("Stop releases late tab selections and cancels session setup", { timeout: 30_000 }, async (t) => {
  const pending = Promise.withResolvers();
  const session = Promise.withResolvers();
  const server = buildServer({
    env: { OPENAI_API_KEY: "test-only" },
    fetchImpl: () => {
      pending.resolve();
      return session.promise;
    },
  });
  server.listen(0, "127.0.0.1");
  await once(server, "listening");
  t.after(() => {
    session.resolve(Response.json({ value: "test" }));
    server.close();
    server.closeAllConnections();
  });
  const origin = `http://127.0.0.1:${server.address().port}`;
  const browser = await chromium.launch({ timeout: 10_000 });
  t.after(() => browser.close());
  const page = await browser.newPage();
  page.setDefaultTimeout(5000);
  const external = [];
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.name));
  await page.route("**/*", (route) => {
    if (new URL(route.request().url()).origin === origin) return route.continue();
    external.push(route.request().method());
    return route.abort();
  });

  await page.goto(`${origin}/source.html`);
  await page.click("#playButton");
  await page.waitForFunction(() => document.querySelector("#caption").textContent.length > 0);
  await page.click("#stopSourceButton");

  // Stand in for the browser's tab picker. Never capture a screen or microphone.
  await page.goto(origin);
  await page.evaluate(() => {
    window.tracks = [];
    navigator.mediaDevices.getDisplayMedia = () => {
      window.picker = Promise.withResolvers();
      return window.picker.promise;
    };
    window.choose = () => {
      const stream = new AudioContext().createMediaStreamDestination().stream;
      window.tracks.push(stream.getAudioTracks()[0]);
      window.picker.resolve(stream);
    };
  });

  await page.click("#startButton");
  await page.click("#stopButton");
  await page.evaluate(() => window.choose());
  await page.waitForFunction(() => window.tracks[0].readyState === "ended");

  await page.click("#startButton");
  await page.evaluate(() => window.choose());
  await pending.promise;
  const cancelled = page.waitForEvent("requestfailed", {
    predicate: (request) => request.url() === `${origin}/session`,
  });
  await page.click("#stopButton");
  await cancelled;
  session.resolve(Response.json({ value: "test" }));
  assert.equal(await page.textContent("#statusText"), "Stopped");
  assert.ok(await page.isEnabled("#startButton"));
  assert.ok(await page.evaluate(() => window.tracks.every((track) => track.readyState === "ended")));
  assert.deepEqual(external, []);
  assert.deepEqual(errors, []);
});
