import assert from "node:assert/strict";
import { readFileSync, readdirSync } from "node:fs";
import { test } from "node:test";
import { chromium, type Frame, type Page } from "playwright-core";
import { createServer, preview } from "vite";

async function openGuide(page: Page, origin: string, language: string) {
  // Reproduce the publisher's asset list and the guide's sandbox and resize handler.
  const guide = readFileSync("../../guides/conversation-evaluation/README.md", "utf8");
  const iframe = guide.match(new RegExp(`<iframe id="${language}-comparison".*?</iframe>`))?.[0];
  const resize = guide.match(/<script id="audio-comparison-resize">[\s\S]*?<\/script>/)?.[0];
  assert.ok(iframe && resize);
  const root = "/audio_understanding_voice_tuning/";
  const guidePath = root + "guides/conversation-evaluation/";
  await page.route(origin + root + "**", route => {
    const path = new URL(route.request().url()).pathname;
    if (!guide.includes("../../" + path.slice(root.length))) return route.abort();
    return route.fulfill({ path: "../../" + path.slice(root.length) });
  });
  await page.route(origin + guidePath, route => route.fulfill({
    contentType: "text/html", body: iframe + resize
  }));
  await page.goto(origin + guidePath);
  await page.frameLocator("iframe").getByRole("tablist").waitFor();
}

async function checkHeight(page: Page, frame: Frame) {
  const height = await frame.locator("[data-enhanced]").evaluate(el => Math.ceil(el.getBoundingClientRect().height));
  await page.waitForFunction(h => document.querySelector("iframe")?.style.height === h + "px", height);
  return height;
}

async function checkPlayer(frame: Frame, language: string) {
  const example = frame.locator("[data-listening-example]:visible");
  const tabs = example.getByRole("tab");
  const panels = example.locator('[role="tabpanel"]');
  const audio = example.locator("audio");
  const scores = example.locator(".call-scores button");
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
        const selectedCells = example.locator(`[data-call="${i}"][data-selected]`);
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

test("recorded listening examples", { timeout: 120000 }, async t => {
  const dev = await createServer({ server: { port: 0 } });
  t.after(() => dev.close());
  await dev.listen();
  const build = await preview({ preview: { port: 0 } });
  t.after(() => build.close());
  const browser = await chromium.launch(process.env.CHROME_PATH
    ? { executablePath: process.env.CHROME_PATH } : { channel: "chrome" });
  t.after(() => browser.close());

  await t.test("the static build includes just four audio files", () => {
    const files = readdirSync("dist", { recursive: true, encoding: "utf8" });
    assert.equal(files.filter(name => /\.(wav|mp3)$/.test(name)).length, 4);
  });

  for (const server of [dev, build]) {
    const origin = new URL(server.resolvedUrls!.local[0]).origin;
    const mode = server === dev ? "dev" : "preview";
    await t.test(`language links work without a page reload on ${mode}`, async t => {
      const page = await browser.newPage({ viewport: { width: 390, height: 844 } });
      t.after(() => page.close());
      page.setDefaultTimeout(10000);
      await page.goto(origin + "/?language=arabic");
      const nav = page.getByRole("navigation");
      const arabic = nav.getByRole("link", { name: "Arabic" });
      const hindi = nav.getByRole("link", { name: "Hindi" });
      const selected = page.locator("[data-listening-example]:visible");
      async function checkLanguage(language: string) {
        await page.locator(`[data-listening-example="${language}"]:visible`).waitFor();
        assert.equal(await selected.count(), 1);
        assert.equal(await nav.locator("[aria-current=page]").getAttribute("href"), "?language=" + language);
        assert.equal(new URL(page.url()).searchParams.get("language"), language);
        assert.equal(await page.title(), await page.getByRole("heading", { level: 1 }).innerText());
      }

      await checkLanguage("arabic");
      // A normal click must still switch examples if the browser blocks document navigation.
      await page.route("**/*", route => route.request().isNavigationRequest() ? route.abort() : route.continue());
      await selected.locator("audio").first().evaluate((audio: HTMLAudioElement) => audio.play());
      await hindi.click();
      await checkLanguage("hindi");
      assert.ok(await page.locator("audio").evaluateAll(clips => clips.every(c => (c as HTMLAudioElement).paused)));
      await arabic.press("Enter");
      await checkLanguage("arabic");
      await page.goBack();
      await checkLanguage("hindi");
      await page.goForward();
      await checkLanguage("arabic");
    });
  }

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
    for (const mode of ["disk", "dev", "preview", "guide"]) {
      await t.test(`${language} on ${mode}`, async t => {
        const server = mode === "dev" ? dev : build;
        const origin = new URL(server.resolvedUrls!.local[0]).origin;
        const page = await browser.newPage({ offline: mode === "disk" });
        t.after(() => page.close());
        page.setDefaultTimeout(10000);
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
        } else if (mode === "disk") {
          await page.goto(file);
        } else {
          await page.goto(origin);
          if (language === "arabic") await page.getByRole("link", { name: "Arabic" }).click();
          await page.locator(`[data-listening-example="${language}"]`).waitFor();
          assert.equal(await page.locator("nav [aria-current]").getAttribute("href"), "?language=" + language);
          for (const clip of await page.locator("[data-listening-example]:visible audio").all()) {
            const url = await clip.evaluate((audio: HTMLAudioElement) => audio.src);
            assert.equal(await clip.locator("a").evaluate((link: HTMLAnchorElement) => link.href), url);
            const range = await fetch(url, { headers: { Range: "bytes=0-3" } });
            assert.equal(range.status, 206);
            assert.equal((await range.arrayBuffer()).byteLength, 4);
          }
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
