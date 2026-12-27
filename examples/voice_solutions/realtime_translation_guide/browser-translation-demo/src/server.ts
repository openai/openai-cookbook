import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { existsSync, readFileSync } from "node:fs";
import path from "node:path";
import { pipeline } from "node:stream/promises";
import { parseEnv } from "node:util";
import send from "@fastify/send";

import { createClientSecret, normalizeTargetLanguage } from "./session.ts";

const MAX_JSON_BYTES = 1_000_000;

interface ServerOptions {
  env?: NodeJS.ProcessEnv;
  fetchImpl?: typeof fetch;
}

export function buildServer(options?: ServerOptions) {
  return createServer(demoHandler(options));
}

export function demoHandler({ env = process.env, fetchImpl = fetch }: ServerOptions = {}) {
  return async (request: IncomingMessage, response: ServerResponse, next?: () => void) => {
    try {
      const [pathname] = (request.url ?? "/").split("?", 1);

      if (request.method === "POST" && pathname === "/session") {
        await handleSessionRequest(request, response, env, fetchImpl);
        return;
      }

      // In development, let Vite handle everything except sessions and recording byte ranges.
      if (next && pathname !== "/source-speech.wav") return next();
      if (request.method !== "GET" && request.method !== "HEAD") {
        sendJson(response, 405, { error: "Method not allowed." });
        return;
      }

      const root = path.resolve(import.meta.dirname, next ? "public" : "../dist");
      const file = await send(request, pathname, { root, cacheControl: false });
      if (file.type === "directory") {
        response.writeHead(404).end();
        return;
      }
      response.writeHead(file.statusCode, { ...file.headers, "Cache-Control": "no-store" });
      await pipeline(file.stream, response);
    } catch {
      if (response.headersSent) response.destroy();
      else sendJson(response, 500, { error: "Unexpected server error." });
    }
  };
}

export function loadEnvFiles(env = process.env, cwd = process.cwd()) {
  const candidates = [
    path.join(cwd, ".env"),
    path.join(cwd, "..", ".env"),
  ];

  for (const candidate of candidates) {
    if (existsSync(candidate)) {
      for (const [key, value] of Object.entries(parseEnv(readFileSync(candidate, "utf8")))) {
        if (env[key] === undefined) env[key] = value;
      }
    }
  }
}

async function handleSessionRequest(
  request: IncomingMessage,
  response: ServerResponse,
  env: NodeJS.ProcessEnv,
  fetchImpl: typeof fetch,
) {
  const { host, origin } = request.headers;
  const local = ["127.0.0.1", "localhost", "::1"].includes(getListenHost(env));
  if (
    !host ||
    (local && !/^(?:localhost|127\.0\.0\.1|\[::1\])(?::\d+)?$/i.test(host)) ||
    (origin !== undefined && origin !== `http://${host}` && origin !== `https://${host}`)
  ) {
    sendJson(response, 403, { error: "Use the demo page to start translation." });
    return;
  }
  if (!/^application\/json(?:\s*;|$)/i.test(request.headers["content-type"] ?? "")) {
    sendJson(response, 415, { error: "Expected a JSON request." });
    return;
  }

  let body: unknown;
  try {
    body = await readJson(request);
  } catch {
    sendJson(response, 400, { error: "Invalid JSON body." });
    return;
  }

  let targetLanguage: string;
  try {
    targetLanguage = normalizeTargetLanguage(
      body && typeof body === "object" && "targetLanguage" in body ? body.targetLanguage : undefined,
    );
  } catch (error) {
    sendJson(response, 400, {
      error: error instanceof Error ? error.message : "Invalid target language.",
    });
    return;
  }

  if (!env.OPENAI_API_KEY) {
    sendJson(response, 500, { error: "OPENAI_API_KEY is not configured." });
    return;
  }

  const client = new AbortController();
  response.once("close", () => {
    if (!response.writableEnded) client.abort();
  });
  try {
    const result = await createClientSecret({
      apiKey: env.OPENAI_API_KEY,
      signal: client.signal,
      targetLanguage,
      model: env.OPENAI_TRANSLATION_MODEL,
      inputTranscriptionModel: env.OPENAI_INPUT_TRANSCRIPTION_MODEL,
      fetchImpl,
    });
    sendJson(response, 200, result);
  } catch {
    if (!client.signal.aborted) {
      sendJson(response, 502, {
        error: "Could not create a translation session. Check API access and model settings.",
      });
    }
  }
}

async function readJson(request: IncomingMessage): Promise<unknown> {
  const chunks: Buffer[] = [];
  let totalBytes = 0;

  for await (const chunk of request) {
    totalBytes += chunk.length;
    if (totalBytes > MAX_JSON_BYTES) {
      throw new Error("JSON body is too large.");
    }
    chunks.push(chunk);
  }

  return JSON.parse(Buffer.concat(chunks).toString("utf8"));
}

function sendJson(response: ServerResponse, status: number, body: unknown) {
  response.writeHead(status, {
    "Cache-Control": "no-store",
    "Content-Type": "application/json; charset=utf-8",
  });
  response.end(JSON.stringify(body));
}

export function getListenHost(env = process.env) {
  return env.HOST || "127.0.0.1";
}

// Node 22.12 and 24.0 predate import.meta.main.
if (import.meta.filename === process.argv[1]) {
  loadEnvFiles();
  const port = Number.parseInt(process.env.PORT ?? "5173", 10);
  const host = getListenHost(process.env);
  const server = buildServer().listen(port, host, () => {
    const address = server.address();
    if (address && typeof address !== "string") {
      const hostname = host.includes(":") ? `[${host}]` : host;
      console.log(`Browser Realtime Translation demo listening at http://${hostname}:${address.port}`);
    }
  });
}
