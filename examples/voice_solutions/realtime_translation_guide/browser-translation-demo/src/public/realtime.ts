import OpenAI from "openai";
import { type OpenAIRealtimeWebRTC, WebRTCError } from "openai/realtime/webrtc";

export async function createTranslationClient(targetLanguage: string, signal: AbortSignal) {
  const response = await fetch("/session", {
    signal: AbortSignal.any([signal, AbortSignal.timeout(20_000)]),
    method: "POST",
    redirect: "error",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ targetLanguage }),
  });
  const body: { client_secret?: string; error?: string } | null = await response.json().catch(() => null);
  if (!response.ok) throw new Error(body?.error ?? "Could not create a translation session.");
  if (typeof body?.client_secret !== "string" || !body.client_secret.trim()) {
    throw new Error("Missing translation client secret.");
  }

  // The server issues a short-lived token for this call. Never use a standard API key here.
  return new OpenAI({
    apiKey: body.client_secret,
    dangerouslyAllowBrowser: true,
    // The translation endpoint allows authorization and SDP headers on cross-origin requests.
    defaultHeaders: {
      "X-Stainless-Lang": null,
      "X-Stainless-Package-Version": null,
      "X-Stainless-OS": null,
      "X-Stainless-Arch": null,
      "X-Stainless-Runtime": null,
      "X-Stainless-Runtime-Version": null,
      "X-Stainless-Retry-Count": null,
      "X-Stainless-Timeout": null,
    },
    maxRetries: 0,
    logLevel: "off",
    fetchOptions: { redirect: "error" },
  });
}

export async function connectTranslation(
  connection: OpenAIRealtimeWebRTC,
  client: OpenAI,
  signal: AbortSignal,
) {
  try {
    await connection.connect({
      signal,
      timeoutMs: 20_000,
      // realtime.calls.create targets standard calls. Translation takes raw SDP at its own path.
      exchangeSdp: (offer, { signal }) =>
        client.post<string>("/realtime/translations/calls", {
          body: offer,
          headers: { "Content-Type": "application/sdp", Accept: "application/sdp" },
          signal,
        }),
    });
  } catch (error) {
    if (error instanceof WebRTCError && error.cause instanceof OpenAI.APIError) {
      const status = error.cause.status;
      throw new Error(status ? `Translation call failed (HTTP ${status}).` : "Translation call failed.");
    }
    throw error;
  }
}
