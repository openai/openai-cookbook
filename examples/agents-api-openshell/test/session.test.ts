import assert from "node:assert/strict";
import test, { type TestContext } from "node:test";
import { setImmediate } from "node:timers/promises";
import { SandboxSession } from "../src/session.js";

// Exercise the SDK's request serialization and SSE parser without a network or gateway.
function fixture(t: TestContext, {
  provisioning = Promise.resolve(), connect = true, completeFirst = true, deleteStatus = 0,
  failSubscription = false, failSubmission = false, failCreate = false, conflictOnce = false,
} = {}) {
  const calls: string[] = [];
  const sessionId = "session-test";
  const environmentId = "environment-test";
  const remoteUrl = "https://api.openai.com/v1";
  const applicationKey = "sk-example-application-only";
  const executorKey = "sk-example-executor-only";
  const turn = { subagent_id: null };
  const encoder = new TextEncoder();
  let submissions = 0;
  let stream!: ReadableStreamDefaultController<Uint8Array>;
  const emit = (type: string, data = {}) => {
    stream.enqueue(encoder.encode(`event: ${type}\ndata: ${JSON.stringify({ type, ...data })}\n\n`));
  };
  const session = new SandboxSession({ applicationKey, executorKey }, async (input, options) => {
    const path = new URL(String(input)).pathname;
    const method = options?.method;
    assert.equal(new URL(String(input)).origin, "https://api.openai.com");
    assert.ok(!String(options?.body).includes(executorKey));
    assert.equal(new Headers(options?.headers).get("authorization"), "Bearer " + applicationKey);
    if (method === "POST" && path === "/v1/agents/sessions") {
      calls.push("create session");
      if (failCreate) return new Response("sensitive diagnostics", { status: 401 });
      assert.deepEqual(JSON.parse(String(options?.body)).environment,
        { type: "self_hosted", workspace_directory: "/workspace" });
      return Response.json({
        id: sessionId, status: "idle", environment: {
          type: "self_hosted", id: environmentId, remote_url: remoteUrl,
        },
      });
    }
    if (path === `/v1/agents/sessions/${sessionId}/events`) {
      if (method === "GET") {
        calls.push("subscribe");
        if (failSubscription) return new Response("sensitive diagnostics", { status: 403 });
        return new Response(new ReadableStream({ start: (controller) => { stream = controller; } }), {
          headers: { "Content-Type": "text/event-stream" },
        });
      }
      assert.equal(method, "POST");
      const { events } = JSON.parse(String(options?.body));
      if (events[0].type === "agent.session.input.cancel") {
        calls.push("cancel");
        emit("agent.session.turn.cancelled", { turn_id: String(submissions), turn });
        emit("agent.session.idle");
      } else {
        assert.equal(events[0].type, "agent.session.input.message");
        assert.ok(new Headers(options?.headers).get("idempotency-key"));
        calls.push("submit");
        if (failSubmission) return new Response("sensitive diagnostics", { status: 500 });
        const turn_id = String(++submissions);
        emit("agent.session.turn.created", { turn_id, turn });
        if (submissions === 1 && completeFirst) {
          emit("agent.session.turn.completed", { turn_id, turn });
          emit("agent.session.idle");
        }
      }
      return new Response(null, { status: 202 });
    }
    assert.equal(method, "DELETE");
    assert.equal(path, `/v1/agents/sessions/${sessionId}`);
    calls.push("delete session");
    if (conflictOnce) {
      conflictOnce = false;
      return new Response(null, { status: 409 });
    }
    if (deleteStatus) return new Response(null, { status: deleteStatus });
    return Response.json({ id: sessionId, deleted: true });
  });
  t.after(async () => { await session.stop(); });
  t.mock.method(session.sandbox, "create", async (id: string, url: string, key: string) => {
    assert.deepEqual([id, url, key], [environmentId, remoteUrl, executorKey]);
    calls.push("create sandbox");
    if (connect) emit("agent.session.environment.connected");
    await provisioning;
  });
  t.mock.method(session.sandbox, "phase", async () => "Ready");
  t.mock.method(session.sandbox, "delete", async () => { calls.push("delete sandbox"); });

  return { session, calls, emit, end: () => stream.close() };
}

test("opens the SDK event stream before provisioning and cleans up on EOF", { timeout: 5_000 }, async (t) => {
  const { session, calls, end } = fixture(t);
  await session.start();
  assert.equal(await session.runTurn("test turn"), "completed");
  const running = session.runTurn("test interruption");
  await assert.rejects(session.runTurn("test overlapping input"), /already active/);
  await session.cancelTurn();
  assert.equal(await running, "cancelled");
  end();
  assert.equal(await session.closing, "The Agents API event stream disconnected.");
  assert.equal(await session.stop(), true);
  assert.deepEqual(calls, [
    "create session", "subscribe", "create sandbox", "submit", "submit", "cancel",
    "delete sandbox", "delete session",
  ]);
});

test("waits for a current connection if the executor disconnects during creation", async (t) => {
  const gate = Promise.withResolvers<void>();
  const { session, emit } = fixture(t, { provisioning: gate.promise });
  let ready = false;
  const startup = session.start().then(() => { ready = true; });
  await setImmediate();
  await assert.rejects(session.runTurn("too early"), /unavailable/);
  emit("agent.session.environment.disconnected");
  await setImmediate();
  gate.resolve();
  await setImmediate();
  assert.equal(ready, false);
  await assert.rejects(session.runTurn("still too early"), /unavailable/);
  emit("agent.session.environment.connected");
  await startup;
  assert.equal(await session.runTurn("ready"), "completed");
});

test("shutdown waits for in-flight creation before deleting exactly once", async (t) => {
  const gate = Promise.withResolvers<void>();
  const { session, calls } = fixture(t, { provisioning: gate.promise });
  const startup = assert.rejects(session.start(), /closing/);
  await setImmediate();
  const stopped = session.stop();
  assert.equal(session.stop(), stopped);
  await setImmediate();
  assert.equal(calls.at(-1), "create sandbox");
  gate.resolve();
  await startup;
  assert.ok(await stopped);
  assert.deepEqual(calls.slice(3), ["delete sandbox", "delete session"]);
});

test("times out registration and still releases both resources", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { session, calls } = fixture(t, { connect: false });
  const startup = assert.rejects(session.start(), /closing/);
  await setImmediate();
  t.mock.timers.tick(75_000);
  await startup;
  assert.match(await session.closing ?? "", /registration/);
  assert.ok(await session.stop());
  assert.deepEqual(calls.slice(-2), ["delete sandbox", "delete session"]);
});

test("a stalled turn triggers cancellation before deletion", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { session, calls } = fixture(t, { completeFirst: false });
  await session.start();
  const turn = assert.rejects(session.runTurn("wait"), /closed/);
  await setImmediate();
  t.mock.timers.tick(180_000);
  await turn;
  assert.match(await session.closing ?? "", /turn to finish/);
  assert.ok(await session.stop());
  assert.deepEqual(calls.slice(-3), ["cancel", "delete sandbox", "delete session"]);
});

test("a prolonged disconnect closes the session", async (t) => {
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const { session, emit } = fixture(t);
  await session.start();
  emit("agent.session.environment.disconnected");
  await setImmediate();
  t.mock.timers.tick(30_000);
  assert.match(await session.closing ?? "", /did not reconnect/);
  assert.ok(await session.stop());
});

test("treats a missing session as deleted but reports a permissions error", async (t) => {
  for (const deleteStatus of [404, 403]) {
    const { session, calls } = fixture(t, { deleteStatus });
    await session.start();
    assert.equal(await session.stop(), deleteStatus === 404);
    assert.deepEqual(calls.slice(3), ["delete sandbox", "delete session"]);
  }
});

test("retries a session deletion conflict without repeating sandbox deletion", async (t) => {
  const { session, calls } = fixture(t, { conflictOnce: true });
  await session.start();
  assert.ok(await session.stop());
  assert.deepEqual(calls.slice(3), ["delete sandbox", "delete session", "delete session"]);
});

test("creation and subscription failures release only acquired resources and hide diagnostics", async (t) => {
  for (const failCreate of [true, false]) {
    const { session, calls } = fixture(t, { failCreate, failSubscription: true });
    await assert.rejects(session.start(), failCreate ? /HTTP 401/ : /HTTP 403/);
    assert.doesNotMatch(await session.closing ?? "", /sensitive/);
    assert.ok(await session.stop());
    assert.deepEqual(calls, failCreate ? ["create session"] : ["create session", "subscribe", "delete session"]);
  }
});

test("an ambiguous prompt failure cancels once without resubmitting", async (t) => {
  const { session, calls } = fixture(t, { failSubmission: true });
  await session.start();
  await assert.rejects(session.runTurn("one prompt"), /closed/);
  assert.equal(await session.closing, "The Agents API could not confirm prompt submission (HTTP 500).");
  assert.ok(await session.stop());
  assert.deepEqual(calls.slice(3), ["submit", "cancel", "delete sandbox", "delete session"]);
});

test("a fatal stream event during an active turn still triggers cleanup", async (t) => {
  const { session, calls, emit } = fixture(t, { completeFirst: false });
  await session.start();
  const turn = assert.rejects(session.runTurn("wait"), /closed/);
  await setImmediate();
  emit("agent.session.environment.failed");
  await turn;
  assert.equal(await session.closing, "Executor registration failed.");
  assert.ok(await session.stop());
  assert.deepEqual(calls.slice(-3), ["cancel", "delete sandbox", "delete session"]);
});

test("deduplicates simultaneous cancellations and lets the next turn run", async (t) => {
  const { session, calls } = fixture(t, { completeFirst: false });
  await session.start();
  const first = session.runTurn("first");
  await Promise.all([session.cancelTurn(), session.cancelTurn()]);
  assert.equal(await first, "cancelled");
  const second = session.runTurn("second");
  await session.cancelTurn();
  assert.equal(await second, "cancelled");
  assert.deepEqual(calls.slice(3), ["submit", "cancel", "submit", "cancel"]);
});
