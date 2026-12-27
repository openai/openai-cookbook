import assert from "node:assert/strict";
import { spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { createInterface } from "node:readline";
import { test, type TestContext } from "node:test";
import { chromium, type Frame, type Page } from "playwright-core";

async function startPlayer(t: TestContext) {
  const args = ["-m", "uvicorn", "server:app", "--host", "127.0.0.1", "--port", "0", "--no-use-colors"];
  const server = spawn("python", args, { cwd: "..", stdio: ["ignore", "ignore", "pipe"] });
  t.after(() => { server.kill(); });
  const logs = [];
  for await (const line of createInterface({ input: server.stderr })) {
    const origin = line.match(/http:\/\/127\.0\.0\.1:\d+/)?.[0];
    if (origin) return origin;
    logs.push(line);
  }
  throw new Error(logs.join("\n"));
}

async function openGuide(page: Page, origin: string, language: string) {
  // Reproduce the publisher's asset list and the guide's sandbox and resize handler.
  const guide = readFileSync("../../../audio_understanding_voice_tuning_guide.md", "utf8");
  const iframe = guide.match(new RegExp(`<iframe id="${language}-comparison".*?</iframe>`))?.[0];
  const resize = guide.match(/<script id="audio-comparison-resize">[\s\S]*?<\/script>/)?.[0];
  assert.ok(iframe && resize);
  const root = "/audio_understanding_voice_tuning/";
  await page.route(origin + root + "**", route => {
    const path = new URL(route.request().url()).pathname;
    if (!guide.includes(path.slice(1))) return route.abort();
    return route.fulfill({ path: "../../" + path.slice(root.length) });
  });
  await page.route(origin + "/guide", route => route.fulfill({
    contentType: "text/html", body: iframe + resize
  }));
  await page.goto(origin + "/guide");
  await page.frameLocator("iframe").getByRole("tablist").waitFor();
}

async function checkHeight(page: Page, frame: Frame) {
  const height = await frame.locator("[data-enhanced]").evaluate(el => Math.ceil(el.getBoundingClientRect().height));
  await page.waitForFunction(h => document.querySelector("iframe")?.style.height === h + "px", height);
  return height;
}

async function checkPlayer(frame: Frame, language: string) {
  const tabs = frame.getByRole("tab");
  const panels = frame.locator('[role="tabpanel"]');
  const audio = frame.locator("audio");
  const scores = frame.locator(".call-scores button");
  await tabs.first().waitFor();
  assert.equal(await tabs.count(), 2);
  assert.equal(await scores.count(), language === "arabic" ? 2 : 0);
  async function checkSelection(index: number) {
    for (const i of [0, 1]) {
      const selected = i === index;
      const tab = tabs.nth(i);
      const panel = panels.nth(i);
      assert.equal(await tab.getAttribute("aria-selected"), String(selected));
      assert.equal(await tab.getAttribute("tabindex"), selected ? "0" : "-1");
      assert.equal(await tab.getAttribute("aria-controls"), await panel.getAttribute("id"));
      assert.equal(await panel.getAttribute("aria-labelledby"), await tab.getAttribute("id"));
      assert.equal(await panel.isVisible(), selected);
      if (language === "arabic") {
        const selectedCells = frame.locator(`[data-call="${i}"][data-selected]`);
        assert.equal(await selectedCells.count(), selected ? 4 : 0);
        assert.equal(await scores.nth(i).getAttribute("aria-pressed"), String(selected));
        assert.equal(await scores.nth(i).getAttribute("aria-label"), await tab.textContent());
        assert.equal(await scores.nth(i).getAttribute("aria-controls"), await panel.getAttribute("id"));
      }
    }
  }
  await checkSelection(0);
  for (const [key, next] of [["ArrowLeft", 1], ["ArrowRight", 0], ["End", 1], ["Home", 0]] as const) {
    await tabs.nth(1 - next).press(key);
    await checkSelection(next);
    assert.ok(await tabs.nth(next).evaluate(tab => tab.matches(":focus")));
  }
  for (const i of [0, 1]) {
    const clip = audio.nth(i);
    await clip.evaluate((element: HTMLAudioElement) => element.play());
    assert.equal(await clip.evaluate((element: HTMLAudioElement) => element.paused), false);
    const control = (i === 1 && language === "arabic" ? scores : tabs).nth(1 - i);
    await control.click();
    assert.ok(await control.evaluate(button => button.matches(":focus")));
    assert.ok(await clip.evaluate((element: HTMLAudioElement) => element.paused));
    await checkSelection(1 - i);
  }
}

test("recorded listening examples", { timeout: 60000 }, async t => {
  const origin = await startPlayer(t);
  const browser = await chromium.launch(process.env.CHROME_PATH
    ? { executablePath: process.env.CHROME_PATH } : { channel: "chrome" });
  t.after(() => browser.close());

  await t.test("FastAPI supports seeking and limits file access", async () => {
    const response = await fetch(origin + "/fixtures/audio/lakshmi-before.wav", {
      headers: { Range: "bytes=0-3" }
    });
    assert.equal(response.status, 206);
    assert.equal(await response.text(), "RIFF");
    for (const path of [
      "/fixtures/audio/spanish-baseline.wav",
      "/fixtures/audio/..%2F..%2Frecorded-listening-examples%2Fserver.py",
      "/fixtures/audio/..%5C..%5Crecorded-listening-examples%5Cserver.py",
      "/server.py", "/.env", "/local-runs/"
    ]) {
      assert.equal((await fetch(origin + path)).status, 404);
    }
  });

  for (const language of ["hindi", "arabic"]) {
    const file = new URL(`../${language}.html`, import.meta.url).href;
    await t.test(`${language} without scripts`, async t => {
      const page = await browser.newPage({ javaScriptEnabled: false, offline: true });
      t.after(() => page.close());
      await page.goto(file);
      assert.equal(await page.locator("audio[controls]:visible").count(), 2);
      assert.equal(await page.locator("h5:visible").count(), 2);
      assert.equal(await page.getByRole("tablist").count(), 0);
    });
    for (const mode of ["disk", "app", "guide"]) {
      await t.test(`${language} on ${mode}`, async t => {
        const page = await browser.newPage({ offline: mode === "disk" });
        t.after(() => page.close());
        page.setDefaultTimeout(5000);
        const errors: string[] = [];
        page.on("pageerror", error => errors.push(error.message));
        await page.route("**/*", route => {
          const url = new URL(route.request().url());
          if (url.protocol === "file:" || url.origin === origin) return route.continue();
          errors.push(url.href);
          return route.abort();
        });
        if (mode === "guide") {
          await openGuide(page, origin, language);
        } else if (mode === "app") {
          await page.goto(origin);
          if (language === "arabic") await page.getByRole("link", { name: "Arabic" }).click();
          await page.locator(`[data-listening-example="${language}"]`).waitFor();
          assert.equal(await page.locator("nav [aria-current]").getAttribute("href"), "?language=" + language);
        } else {
          await page.goto(file);
        }
        const frame = page.frames().at(-1)!;
        await checkPlayer(frame, language);
        if (mode === "guide") {
          const initial = await checkHeight(page, frame);
          await page.locator("iframe").evaluate((element: HTMLIFrameElement) => {
            element.style.height = "1px";
            element.contentWindow?.postMessage({ type: "audio-perception-request-resize" }, "*");
          });
          assert.equal(await checkHeight(page, frame), initial);
          if (language === "hindi") {
            await frame.locator("summary").click();
            assert.ok(await checkHeight(page, frame) > initial);
          }
        }
        assert.deepEqual(errors, []);
      });
    }
  }
});
