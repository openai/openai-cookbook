import assert from "node:assert/strict"
import { once } from "node:events"
import { createServer } from "node:http"
import test from "node:test"

import next from "next"
import { chromium } from "playwright-core"

test("theme contrast, media permissions and meeting controls", async (t) => {
  const app = next({ dev: false })
  await app.prepare()
  const server = createServer(app.getRequestHandler()).listen(0, "127.0.0.1")
  t.after(async () => {
    server.close()
    await app.close()
  })
  await once(server, "listening")
  const address = server.address()
  assert(address && typeof address !== "string")
  const origin = `http://127.0.0.1:${address.port}`
  const browser = await chromium.launch({ channel: process.env.CHROME_CHANNEL })
  t.after(() => browser.close())
  const page = await browser.newPage({ viewport: { width: 320, height: 720 } })
  page.setDefaultTimeout(10000)
  const errors: string[] = []
  page.on("pageerror", (error) => errors.push(error.message))
  await page.addInitScript(() => {
    navigator.mediaDevices.getUserMedia = async () => {
      throw new DOMException("Test device unavailable", "NotReadableError")
    }
    // The fixture has no media transport. LiveKit still processes its join event.
    Object.defineProperty(RTCPeerConnection.prototype, "connectionState", {
      get: () => "connected",
    })
  })
  let denyJoin = true
  await page.route("**/*", (route) => {
    const url = new URL(route.request().url())
    if (url.origin !== origin) {
      errors.push(url.origin)
      return route.abort()
    }
    if (url.pathname === "/api/livekit/participants") {
      return route.fulfill({ json: { participants: [] } })
    }
    if (url.pathname === "/api/livekit/token") {
      if (denyJoin) return route.fulfill({ status: 403, body: "Join denied" })
      return route.fulfill({
        json: {
          serverUrl: origin.replace("http:", "ws:"),
          participantToken: "fixture",
        },
      })
    }
    if (url.pathname.startsWith("/api/")) {
      errors.push(url.pathname)
      return route.abort()
    }
    return route.continue()
  })
  await page.routeWebSocket("**/*", (socket) => {
    socket.send(
      JSON.stringify({
        join: {
          room: { name: "demo", sid: "RM_1" },
          participant: {
            identity: "listener",
            name: "Listener",
            sid: "PA_1",
            state: "ACTIVE",
          },
          serverVersion: "1.9.0",
        },
      })
    )
  })

  const button = (name: string) =>
    page.getByRole("button", { name, exact: true })
  await page.goto(`${origin}/demo`)
  await button("Retry").waitFor()
  for (const mode of ["dark", "light"]) {
    const toggle = button(`Use ${mode} mode`)
    await toggle.click()
    await page.locator(`html.${mode}`).waitFor()
    const colors = () =>
      toggle.evaluate(async (element) => {
        await Promise.all(
          element.getAnimations().map((animation) => animation.finished)
        )
        const { color, backgroundColor } = getComputedStyle(element)
        return [color, backgroundColor]
      })
    await page.mouse.move(0, 0)
    const idle = await colors()
    const pageColors = await page.locator("body").evaluate((body) => {
      const { color, backgroundColor } = getComputedStyle(body)
      return [backgroundColor, color]
    })
    assert.deepEqual(idle, pageColors)
    await toggle.hover()
    assert.deepEqual(await colors(), idle)
  }

  await button("Use system mode").click()
  await page.emulateMedia({ colorScheme: "dark" })
  await page.locator("html.dark").waitFor()
  await page.getByLabel("Your name").press("d")
  assert(await page.locator("html.dark").isVisible())
  assert.equal(
    await page.evaluate(() => document.documentElement.scrollWidth),
    320
  )
  await button("Mute microphone").click()
  await page.getByText("Camera unavailable", { exact: true }).waitFor()
  await button("Retry").click()
  await page.getByText("Camera unavailable", { exact: true }).waitFor()
  await button("Unmute microphone").waitFor()
  await button("Turn camera off").click()
  await button("Retry").waitFor({ state: "hidden" })
  await button("Join now").click()
  await page.getByText("Join denied").waitFor()
  denyJoin = false
  await button("Join now").click()
  await button("Translation language, Off").click()
  const off = page.getByRole("menuitemradio", { name: "Off" })
  await off.press("ArrowDown")
  const spanish = page.getByRole("menuitemradio", { name: "Spanish" })
  assert(await spanish.evaluate((item) => item === document.activeElement))
  await spanish.press("Enter")
  await button("Open translation").click()
  const panel = page.getByRole("dialog", { name: "Translation settings" })
  await panel.getByText("Waiting for remote audio").waitFor()
  await page.getByLabel("Preferred Output language").click()
  await page.getByRole("listbox").waitFor()
  await page.keyboard.press("Escape")
  await page.getByRole("listbox").waitFor({ state: "hidden" })
  assert(await panel.isVisible())
  await button("Leave").click({ trial: true })
  await page.keyboard.press("Escape")
  await panel.waitFor({ state: "hidden" })
  await button("Leave").click()
  await button("Join now").waitFor()
  assert.deepEqual(errors, [])
})
