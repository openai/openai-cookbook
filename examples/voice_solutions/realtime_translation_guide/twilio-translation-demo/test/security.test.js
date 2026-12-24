import { createHmac } from "node:crypto";
import { describe, expect, it } from "vitest";
import { buildApp } from "../src/server.js";
import {
  isAllowedCaller,
  publicWebhookUrl,
  verifyTwilioSignature,
} from "../src/security.js";

function sign(url, params, authToken) {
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
    const origin = "https://demo.example.com";
    const token = "test-token";
    const url = "/choose-language?attempt=1";
    const params = { CallSid: "CA123", From: "+15550101010", SpeechResult: "Spanish" };
    const app = buildApp({ PUBLIC_URL: origin, TWILIO_AUTH_TOKEN: token });
    const headers = {
      "content-type": "application/x-www-form-urlencoded",
      "x-twilio-signature": sign(origin + url, params, token),
    };
    const post = (path, body) =>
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
  });

  it("builds public webhook URLs from PUBLIC_URL so signature validation survives proxies", () => {
    const request = {
      url: "/choose-language?foo=bar",
      headers: { host: "internal.local" },
    };

    expect(publicWebhookUrl(request, { PUBLIC_URL: "https://demo.example.com" })).toBe(
      "https://demo.example.com/choose-language?foo=bar",
    );
  });
});
