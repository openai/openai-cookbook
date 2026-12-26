import { createHmac } from "node:crypto";
import { once } from "node:events";
import { describe, expect, it, vi } from "vitest";
import { buildApp } from "../src/server.ts";
import { createRealtimeTranslationBridge } from "../src/realtime-translation.ts";
import { isAllowedCaller, verifyTwilioSignature } from "../src/security.ts";

vi.mock("../src/realtime-translation.ts", () => ({
  DEFAULT_TRANSLATION_MODEL: "test",
  createRealtimeTranslationBridge: vi.fn(() => ({ close: vi.fn() })),
}));

const origin = "https://demo.example.com";
const token = "test-token";
const config = { PUBLIC_URL: origin, TWILIO_AUTH_TOKEN: token };

function sign(url: string, params: Record<string, string>, authToken: string) {
  const data =
    url +
    Object.keys(params)
      .sort()
      .map((key) => `${key}${params[key]}`)
      .join("");

  return createHmac("sha1", authToken).update(data).digest("base64");
}

describe("Twilio request security", () => {
  it("verifies a signed form with its query string before setting up a stream", async () => {
    const url = "/choose-language?attempt=1";
    const params = { CallSid: "CA123", From: "+15550101010", SpeechResult: "Spanish" };
    const app = buildApp(config);
    const headers = {
      host: "internal.local",
      "x-forwarded-host": "other.example.com, proxy.example.com",
      "content-type": "application/x-www-form-urlencoded",
      "x-twilio-signature": sign(origin + url, params, token),
    };
    const post = (path: string, body: Record<string, string>) =>
      app.inject({
        method: "POST",
        url: path,
        headers,
        payload: new URLSearchParams(body).toString(),
      });

    try {
      const response = await post(url, params);
      expect(response.statusCode).toBe(200);
      expect(response.body).toContain('url="wss://demo.example.com/media-stream"');
      expect(response.body).toContain('name="language" value="es"');
      const changed = await post(url, { ...params, SpeechResult: "French" });
      expect(changed.statusCode).toBe(403);
      const replay = await post("/choose-language?attempt=2", params);
      expect(replay.statusCode).toBe(403);
    } finally {
      await app.close();
    }
  });

  it("validates Twilio signatures for form webhooks", () => {
    const url = "https://demo.example.com/incoming-call";
    const params = { CallSid: "CA123", From: "+15551234567", To: "+15557654321" };
    const authToken = "test-token";
    const signature = sign(url, params, authToken);

    expect(
      verifyTwilioSignature({
        authToken,
        params,
        signature,
        url,
      }),
    ).toBe(true);
  });

  it("rejects invalid Twilio signatures", () => {
    expect(
      verifyTwilioSignature({
        authToken: "test-token",
        params: { CallSid: "CA123" },
        signature: "bad-signature",
        url: "https://demo.example.com/incoming-call",
      }),
    ).toBe(false);
  });

  it("allows callers when no allow-list is configured", () => {
    expect(isAllowedCaller("+15551234567", undefined)).toBe(true);
  });

  it("requires exact caller matches when an allow-list is configured", () => {
    const allowList = "+15551234567, +15557654321";

    expect(isAllowedCaller("+15551234567", allowList)).toBe(true);
    expect(isAllowedCaller("+15550000000", allowList)).toBe(false);
    expect(isAllowedCaller("+15550000000", "invalid")).toBe(false);
  });

  it.each([undefined, "", "  "])("requires a token before listening (%s)", (value) => {
    expect(() => buildApp({ ...config, TWILIO_AUTH_TOKEN: value })).toThrow(
      "TWILIO_AUTH_TOKEN",
    );
  });

  it.each([
    undefined,
    "",
    "invalid",
    "http://demo.example.com",
    "https://user:pass@demo.example.com",
    "https://demo.example.com/path",
    "https://demo.example.com?q=1",
    "https://demo.example.com/#fragment",
  ])("requires a public HTTPS origin (%s)", (value) => {
    expect(() => buildApp({ ...config, PUBLIC_URL: value })).toThrow("PUBLIC_URL");
  });

  it.each(["/incoming-call", "/choose-language"])(
    "checks signatures and callers on %s",
    async (url) => {
      const app = buildApp({
        ...config,
        SKIP_TWILIO_SIGNATURE_VALIDATION: "true",
        ALLOWED_CALLER_NUMBERS: "+12025550101",
      });
      const params = { From: "+12025550102", CallSid: "CA1", SpeechResult: "Spanish" };
      const post = (headers: Record<string, string>) =>
        app.inject({
          method: "POST",
          url,
          headers: { "content-type": "application/x-www-form-urlencoded", ...headers },
          payload: new URLSearchParams(params).toString(),
        });
      try {
        expect((await post({})).statusCode).toBe(403);
        expect((await post({ "x-twilio-signature": "invalid" })).statusCode).toBe(403);
        const denied = await post({ "x-twilio-signature": sign(origin + url, params, token) });
        expect(denied.body).toContain("<Hangup");
        expect(denied.body).not.toContain("<Stream");
      } finally {
        await app.close();
      }
    },
  );
});

describe("Twilio Media Streams", () => {
  const url = "/media-stream";
  const signature = sign("wss://demo.example.com/media-stream", {}, token);
  const connect = (app: ReturnType<typeof buildApp>) => app.injectWS(url, { headers: { "x-twilio-signature": signature } });
  const start = (socket: Awaited<ReturnType<typeof connect>>, callSid: string) =>
    socket.send(
      JSON.stringify({
        event: "start",
        start: {
          callSid,
          streamSid: `MZ${callSid}`,
          customParameters: { callSid, language: "es" },
        },
      }),
    );

  it("rejects unsigned or incorrectly signed requests before upgrading", async () => {
    const app = buildApp({ ...config, SKIP_TWILIO_SIGNATURE_VALIDATION: "true" });
    await app.ready();
    try {
      await expect(app.injectWS(url)).rejects.toThrow("403");
      const headers = { "x-twilio-signature": sign(origin + url, {}, token) };
      await expect(app.injectWS(url, { headers })).rejects.toThrow("403");
      expect(app.websocketServer.clients.size).toBe(0);
    } finally {
      await app.close();
    }
  });

  it.each(["repeated", "mismatched"])("closes a stream with a %s start", async (kind) => {
    const app = buildApp(config, {});
    await app.ready();
    const socket = await connect(app);
    try {
      const closed = once(socket, "close");
      if (kind === "repeated") start(socket, "CA1");
      socket.send(
        JSON.stringify({
          event: "start",
          start: {
            callSid: "CA2",
            streamSid: "MZ2",
            customParameters: { callSid: kind === "mismatched" ? "CA1" : "CA2" },
          },
        }),
      );
      expect((await closed)[0]).toBe(1008);
      await vi.waitFor(async () => {
        expect((await app.inject({ url: "/status" })).json().activeCallers).toBe(0);
      });
    } finally {
      socket.terminate();
      await app.close();
    }
  });

  it("closes both streams and accepts a retry even if reporting the setup error throws", async () => {
    const logger = {
      info: vi.fn().mockRejectedValue(new Error("async logging failed")),
      error: vi.fn((..._args: unknown[]) => {
        throw new Error("logging failed");
      }),
    };
    const app = buildApp({ ...config, MAX_ACTIVE_CALLERS: "2" }, logger);
    await app.ready();
    const sockets: Awaited<ReturnType<typeof connect>>[] = [];
    const open = async () => {
      const socket = await connect(app);
      sockets.push(socket);
      return socket;
    };
    const status = async () => (await app.inject({ url: "/status" })).json();
    try {
      const partial = { close: vi.fn(), sendTwilioMedia: vi.fn() };
      const setupError = new Error("setup failed");
      vi.mocked(createRealtimeTranslationBridge)
        .mockReturnValueOnce(partial)
        .mockImplementationOnce(() => {
          throw setupError;
        });
      const a = await open();
      const b = await open();
      const closed = Promise.all([once(a, "close"), once(b, "close")]);
      start(a, "CA1");
      await vi.waitFor(async () => expect((await status()).waiting).toBe(1));
      start(b, "CA2");
      await closed;
      expect(logger.error).toHaveBeenCalledTimes(1);
      expect(logger.error.mock.calls[0][1]).toBe(setupError);
      expect(partial.close).toHaveBeenCalledTimes(1);
      expect(await status()).toEqual({ activeCallers: 0, activePairs: 0, waiting: 0 });

      start(await open(), "CA1");
      start(await open(), "CA2");
      await vi.waitFor(async () => expect((await status()).activePairs).toBe(1));
    } finally {
      for (const socket of sockets) socket.terminate();
      await app.close();
    }
  });

  it("admits distinct signed streams and protects the active pair", async () => {
    const app = buildApp({ ...config, MAX_ACTIVE_CALLERS: "2" }, {});
    await app.ready();
    vi.mocked(createRealtimeTranslationBridge).mockClear();
    const sockets: Awaited<ReturnType<typeof connect>>[] = [];
    const open = async (id: string) => {
      const socket = await connect(app);
      sockets.push(socket);
      start(socket, id);
      return socket;
    };
    const status = async () => (await app.inject({ url: "/status" })).json();
    try {
      const first = await open("CA1");
      await vi.waitFor(async () => expect((await status()).waiting).toBe(1));
      const duplicate = await open("CA1");
      expect((await once(duplicate, "close"))[0]).toBe(1008);
      expect(await status()).toEqual({ activeCallers: 1, activePairs: 0, waiting: 1 });
      const second = await open("CA2");
      await vi.waitFor(async () => expect((await status()).activePairs).toBe(1));
      const extra = await open("CA3");
      expect((await once(extra, "close"))[0]).toBe(1008);
      expect(await status()).toEqual({ activeCallers: 2, activePairs: 1, waiting: 0 });
      expect(createRealtimeTranslationBridge).toHaveBeenCalledTimes(2);

      const closed = once(second, "close");
      first.send(JSON.stringify({ event: "stop" }));
      await closed;
      expect(await status()).toEqual({ activeCallers: 0, activePairs: 0, waiting: 0 });
    } finally {
      for (const socket of sockets) socket.terminate();
      await app.close();
    }
  });
});
