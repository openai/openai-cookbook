import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { test } from "node:test";
import { chromium } from "playwright-core";

const route = {
  flightNumber: "ELZ4321",
  origin: "DAL",
  destination: "MDW",
  travelDate: "2099-09-21"
};

test("the packaged widget handles host messages offline", async (t) => {
  const html = await readFile("public/flight-widget.html", "utf8");
  const browser = await chromium.launch(process.env.CHROME_PATH
    ? { executablePath: process.env.CHROME_PATH }
    : { channel: "chrome" });
  t.after(() => browser.close());
  const page = await browser.newPage({ offline: true });
  page.setDefaultTimeout(5000);
  const errors: Error[] = [];
  const requests: string[] = [];
  page.on("pageerror", (error) => errors.push(error));
  page.on("request", (request) => requests.push(request.url()));

  // Emulate the host in the parent frame, including the initial ChatGPT result.
  await page.addInitScript((flight) => {
    Object.assign(window, { openai: { toolOutput: { action: "get_upcoming_status", flight } } });
  }, { ...route, status: "ON_TIME", summary: "On time" });
  await page.evaluate((html) => {
    const frame = document.createElement("iframe");
    window.addEventListener("message", ({ source, data }) => {
      if (source !== frame.contentWindow) return;
      if (data.method === "ui/initialize") {
        source?.postMessage({ jsonrpc: "2.0", id: data.id, result: {} }, "*");
      }
      document.title = data.method;
    });
    frame.srcdoc = html;
    document.body.appendChild(frame);
  }, html);
  await page.waitForFunction(() => document.title === "ui/notifications/initialized");
  const widget = page.frameLocator("iframe");
  assert.equal(await widget.locator(".status").textContent(), "Status: ON_TIME");

  const sendResult = (structuredContent: unknown) => page.evaluate((structuredContent) => {
    window.frames[0].postMessage({
      jsonrpc: "2.0", method: "ui/notifications/tool-result", params: { structuredContent }
    }, "*");
  }, structuredContent);

  const summary = '<img src="invalid" onerror="alert(1)">';
  await sendResult({
    action: "search_flights", summary,
    flights: [{ ...route, departTime: "08:00", arriveTime: "09:30", fareUsd: 149 }]
  });
  assert.equal(await widget.locator(".fare").textContent(), "$149");
  assert.equal(await widget.locator(".time").textContent(), "08:00–09:30");
  assert.equal(await widget.locator("#message").textContent(), summary);
  assert.equal(await widget.locator("img").count(), 0);

  await sendResult({ action: "search_flights", flights: [null] });
  await widget.locator("#message.error").waitFor();
  assert.equal(await widget.locator(".card").count(), 0);

  await sendResult({ action: "get_live_status", flight: { ...route, status: "DELAYED" } });
  assert.equal(await widget.locator(".status").textContent(), "Status: DELAYED");
  assert.equal(await widget.locator("#message.error").count(), 0);
  assert.deepEqual(errors, []);
  assert.deepEqual(requests, []);
});
