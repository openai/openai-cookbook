import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { createReadStream, existsSync, readFileSync, statSync } from "node:fs";
import path from "node:path";

import { createClientSecret, normalizeTargetLanguage } from "./session.ts";

const DEFAULT_PUBLIC_ROOT = path.join(import.meta.dirname, "../dist");
const MAX_JSON_BYTES = 1_000_000;

const CONTENT_TYPES: Record<string, string> = {
  ".css": "text/css; charset=utf-8",
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".mjs": "text/javascript; charset=utf-8",
  ".txt": "text/plain; charset=utf-8",
  ".vtt": "text/vtt; charset=utf-8",
  ".wav": "audio/wav",
};

export function buildServer({
  env = process.env,
  fetchImpl = fetch,
  publicRoot = DEFAULT_PUBLIC_ROOT,
} = {}) {
  return createServer(async (request, response) => {
    try {
      const url = new URL(request.url ?? "/", "http://localhost");

      if (request.method === "POST" && url.pathname === "/session") {
        await handleSessionRequest(request, response, { env, fetchImpl });
        return;
      }

      if (request.method === "GET" || request.method === "HEAD") {
        await serveStatic(url.pathname, response, { method: request.method, publicRoot });
        return;
      }

      sendJson(response, 405, { error: "Method not allowed." });
    } catch {
      sendJson(response, 500, { error: "Unexpected server error." });
    }
  });
}

export function loadEnvFiles(env = process.env, cwd = process.cwd()) {
  const candidates = [
    path.join(cwd, ".env"),
    path.join(cwd, "..", ".env"),
  ];

  for (const candidate of candidates) {
    if (existsSync(candidate)) {
      loadEnvFile(candidate, env);
    }
  }
}

export async function handleSessionRequest(request: IncomingMessage, response: ServerResponse,
  { env, fetchImpl }: { env: NodeJS.ProcessEnv; fetchImpl: typeof fetch }) {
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

  let body: { targetLanguage?: unknown };
  try {
    body = await readJson(request);
  } catch {
    sendJson(response, 400, { error: "Invalid JSON body." });
    return;
  }

  let targetLanguage: string;
  try {
    targetLanguage = normalizeTargetLanguage(body?.targetLanguage);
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

async function serveStatic(urlPath: string, response: ServerResponse,
  { method, publicRoot }: { method: string; publicRoot: string }) {
  const filePath = resolvePublicPath(urlPath, publicRoot);
  if (!filePath) {
    sendText(response, 404, "Not found.");
    return;
  }

  response.writeHead(200, {
    "Cache-Control": "no-store",
    "Content-Type": contentTypeFor(filePath),
  });

  if (method === "HEAD") {
    response.end();
    return;
  }

  const file = createReadStream(filePath);
  file.on("error", () => response.destroy());
  response.on("close", () => file.destroy());
  file.pipe(response);
}

function resolvePublicPath(urlPath: string, publicRoot: string) {
  let pathname: string;
  try {
    pathname = decodeURIComponent(urlPath);
  } catch {
    return null;
  }

  const relativePath = pathname === "/" ? "index.html" : pathname.replace(/^\/+/, "");
  const absolutePath = path.resolve(publicRoot, relativePath);
  const rootWithSeparator = `${path.resolve(publicRoot)}${path.sep}`;

  if (
    absolutePath !== path.resolve(publicRoot) &&
    !absolutePath.startsWith(rootWithSeparator)
  ) {
    return null;
  }

  if (absolutePath.includes("\0") || !statSync(absolutePath, { throwIfNoEntry: false })?.isFile()) {
    return null;
  }

  return absolutePath;
}

async function readJson(request: IncomingMessage) {
  const chunks = [];
  let totalBytes = 0;

  for await (const chunk of request) {
    totalBytes += chunk.length;
    if (totalBytes > MAX_JSON_BYTES) {
      throw new Error("JSON body is too large.");
    }
    chunks.push(chunk);
  }

  const rawBody = Buffer.concat(chunks).toString("utf8").trim();
  if (!rawBody) {
    return {};
  }

  try {
    return JSON.parse(rawBody);
  } catch {
    throw new Error("Invalid JSON body.");
  }
}

function loadEnvFile(filePath: string, env: NodeJS.ProcessEnv) {
  const contents = readFileSync(filePath, "utf8");
  for (const line of contents.split(/\r?\n/)) {
    const trimmed = line.trim();
    if (!trimmed || trimmed.startsWith("#")) {
      continue;
    }

    const equalsIndex = trimmed.indexOf("=");
    if (equalsIndex === -1) {
      continue;
    }

    const key = trimmed.slice(0, equalsIndex).trim();
    const value = unquoteEnvValue(trimmed.slice(equalsIndex + 1).trim());
    if (key && env[key] === undefined) {
      env[key] = value;
    }
  }
}

function unquoteEnvValue(value: string) {
  if (
    (value.startsWith('"') && value.endsWith('"')) ||
    (value.startsWith("'") && value.endsWith("'"))
  ) {
    return value.slice(1, -1);
  }
  return value;
}

function sendJson(response: ServerResponse, status: number, body: unknown) {
  response.writeHead(status, {
    "Cache-Control": "no-store",
    "Content-Type": "application/json; charset=utf-8",
  });
  response.end(JSON.stringify(body));
}

function sendText(response: ServerResponse, status: number, body: string) {
  response.writeHead(status, {
    "Cache-Control": "no-store",
    "Content-Type": "text/plain; charset=utf-8",
  });
  response.end(body);
}

function contentTypeFor(filePath: string) {
  return CONTENT_TYPES[path.extname(filePath)] ?? "application/octet-stream";
}

export function getListenHost(env = process.env) {
  return env.HOST || "127.0.0.1";
}

// Node 24.0 and 24.1 support native TypeScript but lack import.meta.main.
if (process.argv[1] === import.meta.filename) {
  loadEnvFiles();
  const port = Number.parseInt(process.env.PORT ?? "5173", 10);
  const host = getListenHost(process.env);
  const server = buildServer();

  server.listen(port, host, () => {
    const address = server.address();
    if (address && typeof address !== "string") {
      console.log(`Browser Realtime Translation demo listening at http://${host}:${address.port}`);
    }
  });
}
