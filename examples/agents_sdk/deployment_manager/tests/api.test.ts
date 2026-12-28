import assert from "node:assert/strict";
import test from "node:test";
import { apiText } from "../frontend/src/api.ts";

test("request failures show the manager's message and keep HTML out of the UI", async (t) => {
  const responses = [
    Response.json({ detail: "Deployment busy" }, { status: 409 }),
    new Response(new TextEncoder().encode("Logs unavailable"), { status: 503 }),
    new Response("<html>Error</html>", { status: 500, headers: { "Content-Type": "text/html" } }),
  ];
  t.mock.method(globalThis, "fetch", async () => responses.shift());
  await assert.rejects(apiText("/logs"), { message: "Deployment busy" });
  await assert.rejects(apiText("/logs"), { message: "Logs unavailable" });
  await assert.rejects(apiText("/logs"), { message: "HTTP 500" });
});
