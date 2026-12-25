import { createHmac, timingSafeEqual } from "node:crypto";

export function verifyTwilioSignature({ authToken, params = {}, signature, url }: {
  authToken: string;
  params?: Record<string, unknown>;
  signature?: string | string[];
  url: string;
}) {
  if (!authToken || typeof signature !== "string" || !signature || !url) {
    return false;
  }

  const data =
    url +
    Object.keys(params)
      .sort()
      .map((key) => `${key}${stringValue(params[key])}`)
      .join("");

  const expected = createHmac("sha1", authToken).update(data).digest("base64");
  return safeEqual(signature, expected);
}

export function twilioConfig(env: NodeJS.ProcessEnv) {
  const authToken = env.TWILIO_AUTH_TOKEN?.trim();
  if (!authToken) {
    throw new Error("Set TWILIO_AUTH_TOKEN before starting the Twilio demo.");
  }

  const url = URL.parse(env.PUBLIC_URL ?? "");
  if (url?.protocol !== "https:" || url.href !== `${url.origin}/`) {
    throw new Error("Set PUBLIC_URL to an HTTPS origin such as https://voice.example.com.");
  }

  return { authToken, host: url.host };
}

export function validateTwilioRequest(
  request: import("fastify").FastifyRequest,
  { authToken, host }: ReturnType<typeof twilioConfig>,
) {
  // Keep the original path and query when validating requests behind a proxy.
  const protocol = request.ws ? "wss" : "https";
  return verifyTwilioSignature({
    authToken,
    params: (request.body ?? {}) as Record<string, unknown>,
    signature: request.headers["x-twilio-signature"],
    url: `${protocol}://${host}${request.url}`,
  });
}

export function isAllowedCaller(from: unknown, allowList?: string) {
  if (!allowList?.trim()) {
    return true;
  }
  return parseAllowList(allowList).has(normalizePhone(from));
}

export function maxActiveCallers(env = process.env) {
  const parsed = Number.parseInt(env.MAX_ACTIVE_CALLERS ?? "", 10);
  return Number.isFinite(parsed) && parsed > 0 ? parsed : Infinity;
}

function parseAllowList(value: string) {
  return new Set(
    String(value ?? "")
      .split(",")
      .map(normalizePhone)
      .filter(Boolean),
  );
}

function normalizePhone(value: unknown) {
  return String(value ?? "").replace(/[^\d+]/g, "");
}

function stringValue(value: unknown) {
  if (Array.isArray(value)) {
    return value.join("");
  }
  return String(value ?? "");
}

function safeEqual(left: string, right: string) {
  const leftBuffer = Buffer.from(left);
  const rightBuffer = Buffer.from(right);
  return (
    leftBuffer.length === rightBuffer.length &&
    timingSafeEqual(leftBuffer, rightBuffer)
  );
}
