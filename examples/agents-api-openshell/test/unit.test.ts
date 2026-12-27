import assert from "node:assert/strict";
import test from "node:test";
import type { AgentSessionEvent } from "openai/resources/beta/agents/agents";
import { hasDenial, isProbe, probe } from "./network.js";
import { parseCommand } from "../src/cli.js";
import { redact, reduceEvent, TextOutput } from "../src/events.js";
import { cleanupResources, readCredentials, retryTransient, SandboxSession, TurnState } from "../src/session.js";

test("reduces SDK events to terminal updates and ignores subagent completion", () => {
  const event = (payload: unknown) => reduceEvent(payload as AgentSessionEvent);
  assert.deepEqual(event({ type: "agent.session.environment.connected", obfuscation: "padding" }),
    { kind: "connected" });
  assert.deepEqual(event({
    type: "agent.session.turn.output_text.delta", item_id: "msg", content_index: 1, delta: "hello",
  }), { kind: "text", phase: "delta", part: "msg:1", text: "hello" });
  const command = { type: "command_execution", command: "pwd", exit_code: 0, output: "raw details" };
  assert.deepEqual(event({ type: "agent.session.turn.item.done", item: command }),
    { kind: "command", phase: "finished", command: "pwd", exitCode: 0 });
  assert.equal(event({ type: "agent.session.turn.completed", turn: { subagent_id: "sub" } }), undefined);
  assert.deepEqual(event({ type: "agent.session.turn.cancelled", turn_id: "root", turn: { subagent_id: null } }),
    { kind: "turn", turnId: "root", outcome: "cancelled" });
  assert.deepEqual(event({ type: "agent.session.failed", session: { private: "details" } }),
    { kind: "fatal", message: "The Agents API marked the session failed." });
});

test("turn requires idle after the root outcome", () => {
  const completed = { kind: "turn", turnId: "root", outcome: "completed" } as const;
  const idle = { kind: "idle" } as const;
  const state = new TurnState();
  assert.equal(state.update(idle), undefined); // An idle update can arrive before turn creation.
  assert.equal(state.update({ kind: "turn-started", turnId: "root" }), undefined);
  assert.equal(state.update({ ...completed, turnId: "previous" }), undefined);
  assert.equal(state.update(idle), undefined);
  assert.equal(state.update(completed), undefined);
  assert.equal(state.update(idle), "completed");

  const cancelled = new TurnState();
  assert.equal(cancelled.update({ kind: "turn-started", turnId: "root" }), undefined);
  assert.equal(cancelled.update(idle), undefined);
  assert.equal(cancelled.update({ kind: "turn", turnId: "root", outcome: "cancelled" }), undefined);
  assert.equal(cancelled.update(idle), "cancelled");
});

test("parses operator commands and rejects paths that leave the workspace", () => {
  assert.deepEqual(parseCommand(""), { kind: "empty" });
  assert.deepEqual(parseCommand(" write outputs/table.csv "), { kind: "prompt", text: "write outputs/table.csv" });
  for (const kind of ["status", "logs", "quit"]) assert.deepEqual(parseCommand("/" + kind), { kind });
  for (const path of ["outputs/My file.txt", "/workspace/outputs/My file.txt"]) {
    assert.deepEqual(parseCommand("/download " + path), {
      kind: "download", path: "/workspace/outputs/My file.txt",
    });
  }
  for (const command of ["/download", "/status extra", "/shell", "/download /workspace",
    "/download ../secret", "/download /workspace/../etc/passwd", "/download /workspace2/file",
    "/download outputs/evil\x00.txt"]) {
    assert.throws(() => parseCommand(command));
  }
});

test("requires two different keys and redacts secrets split across text chunks", () => {
  const applicationKey = "sk-example-application-only";
  const executorKey = "sk-example-executor-only";
  assert.throws(() => readCredentials({ OPENAI_API_KEY: applicationKey }));
  assert.throws(() => readCredentials({ OPENAI_API_KEY: applicationKey, OPENAI_EXECUTOR_API_KEY: applicationKey }),
    /distinct/);
  assert.deepEqual(readCredentials({ OPENAI_API_KEY: applicationKey, OPENAI_EXECUTOR_API_KEY: executorKey }),
    { applicationKey, executorKey });

  const remoteUrl = "https://api.openai.com/example-secret-path";
  const safe = (text: string) => redact(text, [applicationKey, executorKey, remoteUrl]);
  const chunks: string[] = [];
  const output = new TextOutput(safe, (chunk) => { chunks.push(chunk); });
  output.delta("1", "key=sk-example-");
  output.delta("1", "executor-only link=https://api.openai.");
  output.delta("1", "com/example-secret-path");
  output.done("1", "duplicate");
  output.done("2", " plain\x1b");
  output.flush();
  assert.equal(chunks.join(""), "key=[redacted] link=[redacted] plain");
});

test("retries bounded transient failures and skips retries for permanent failures", async () => {
  let attempts = 0;
  const waits: number[] = [];
  const transient = new Error("transient");
  const delay = async (ms: number) => { waits.push(ms); };
  await assert.rejects(retryTransient(async () => {
    attempts++;
    throw transient;
  }, (error) => error === transient, delay), transient);
  assert.equal(attempts, 4);
  assert.deepEqual(waits, [250, 1_000, 3_000]);

  attempts = 0;
  await assert.rejects(retryTransient(async () => {
    attempts++;
    throw new Error("permanent");
  }, () => false, delay), /permanent/);
  assert.equal(attempts, 1);
});

test("attempts session deletion after sandbox deletion fails", async () => {
  const order: string[] = [];
  const result = await cleanupResources(async () => {
    order.push("sandbox");
    throw new Error("gateway unreachable");
  }, async () => {
    order.push("session");
  });
  assert.deepEqual(order, ["sandbox", "session"]);
  assert.deepEqual(result, { sandbox: false, session: true });
});

test("shutdown is idempotent even before session creation", async () => {
  const session = new SandboxSession({
    applicationKey: "sk-example-application-only",
    executorKey: "sk-example-executor-only",
  });
  const stopped = session.stop();
  assert.equal(session.stop(), stopped);
  assert.equal(await stopped, true);
  assert.throws(() => session.start(), /closing/);
});

test("redacts keys and remote URLs across parts even when terminal controls split them", () => {
  for (const value of ["sk-example-application-only", "https://api.openai.com/env/secret"]) {
    for (let split = 0; split <= value.length; split++) {
      let printed = "";
      const output = new TextOutput((text) => redact(text, [value]), (text) => { printed += text; });
      output.delta("1", "before " + value.slice(0, split));
      output.done("1", "duplicate");
      output.done("2", "\x1b\u200b" + value.slice(split));
      output.flush();
      assert.equal(printed, "before [redacted]");
    }
  }
});

test("bounds unbroken output and resumes at the next word", () => {
  let printed = "";
  const output = new TextOutput((text) => text, (text) => { printed += text; });
  output.delta("1", "a".repeat(8192));
  output.delta("1", "b");
  output.done("1", "duplicate");
  output.delta("2", "");
  output.done("2", "still-omitted kept");
  output.flush();
  assert.equal(printed, "[long token omitted] kept");
});

test("only accepts the complete curl probe and a corresponding sandbox audit record", () => {
  for (const command of [probe, `/bin/bash -lc '${probe}'`, `sh -c "${probe}"`]) {
    assert.ok(isProbe(command));
  }
  for (const command of [
    probe + "extra", probe.replace("https:", "https://other.test/https:"),
    probe + " https://other.test", "echo " + probe, `bash -lc '${probe}; false'`, probe + "\nfalse",
  ]) {
    assert.equal(isProbe(command), false);
  }
  const denial = "[1798411459.735] [sandbox] [OCSF ] [ocsf] NET:OPEN [MED] DENIED " +
    "/usr/bin/curl(0) -> example.com:443 [reason:transparent_tcp_policy_denied]";
  assert.ok(hasDenial("other log\n" + denial + "\n"));
  for (const record of [
    "output " + denial, denial.replace("curl", "wget"), denial.replace("443", "4430"),
    denial.replace("example.com", "example.com.invalid"), denial.replace("DENIED", "ALLOWED"),
    denial.replace("transparent_tcp_policy_denied", "timeout"),
  ]) {
    assert.equal(hasDenial(record), false);
  }
});

test("supports opaque credentials and rejects invalid environment and header values", () => {
  const env = { OPENAI_API_KEY: "opaque-application-token", OPENAI_EXECUTOR_API_KEY: "opaque-executor-token" };
  const values = readCredentials(env);
  assert.equal(redact(Object.values(env).join(" "), Object.values(values)), "[redacted] [redacted]");
  for (const token of ["", "short", "key with extra spaces", "opaque-application-token\n", "opaque-\x00executor-token"]) {
    assert.throws(() => readCredentials({ ...env, OPENAI_API_KEY: token }), /OPENAI_API_KEY/);
    assert.throws(() => readCredentials({ ...env, OPENAI_EXECUTOR_API_KEY: token }), /OPENAI_EXECUTOR_API_KEY/);
  }
});

test("prints the last word before a command and ignores a later duplicate text event", () => {
  let printed = "";
  const output = new TextOutput((text) => text, (text) => { printed += text; });
  output.delta("intro", "Checking the file.");
  output.endLine();
  printed += "\n[command] wc -l\n";
  output.done("intro", "Checking the file.");
  output.done("answer", "One line.");
  output.flush();
  assert.equal(printed, "Checking the file.\n[command] wc -l\nOne line.");
});
