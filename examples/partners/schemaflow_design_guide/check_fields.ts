import { spawn } from "node:child_process";
import { once } from "node:events";
import { mkdtempDisposableSync, readFileSync, statSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { isDeepStrictEqual as same } from "node:util";

function isObject(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function buildConfig(report: unknown) {
  if (!isObject(report) || report.change == null || report.plan == null) {
    throw new Error("Expected a SchemaFlow review with a change and a plan.");
  }
  // A present but non-object section has no matching fields.
  const change = isObject(report.change) ? report.change : {};
  const plan = isObject(report.plan) ? report.plan : {};
  const fields = {
    column: same(
      [change.target_table, change.column, change.data_type, change.nullable],
      ["ODS.ODS_CUSTOMER_PROFILE", "LOYALTY_TIER", "VARCHAR(20)", true],
    ),
    backfill: same(
      [change.source_table, change.join_key, change.only_current],
      ["CORE.DIM_CUSTOMER", "CUSTOMER_ID", true],
    ),
    index: change.unique_index === false &&
      same(change.index_columns, ["CUSTOMER_ID", "LOYALTY_TIER"]),
    impact: same(report.impact, {
      downstream: ["CORE.VW_CUSTOMER_PROFILE", "MARTS.CUSTOMER_LOYALTY_SUMMARY"],
      reject_duplicate_current_rows: true,
      reject_oversized_tiers: true,
      preserve_unmatched_rows: true,
    }),
    rehearsal: same(plan.steps, [
      "check_inputs", "add_column", "backfill", "create_index", "verify", "rollback",
    ]),
  };

  // Feed the template only constants, never file references or user text.
  const tests = Object.entries(fields).map(([description, ok]) => ({
    description,
    vars: { field: ok ? "match" : "drift" },
    assert: [{ type: "equals", value: "match" }],
  }));
  return { prompts: ["{{field}}"], providers: ["echo"], tests };
}

function validResults(report: unknown): boolean {
  if (!isObject(report) || !isObject(report.results)) return false;
  const rows = report.results.results;
  const expected = new Set(["column", "backfill", "index", "impact", "rehearsal"]);
  if (!Array.isArray(rows) || rows.length !== expected.size) return false;

  return rows.every((row: unknown) =>
    isObject(row) && row.success === true &&
    isObject(row.provider) && row.provider.id === "echo" &&
    isObject(row.testCase) && typeof row.testCase.description === "string" &&
    expected.delete(row.testCase.description)
  );
}

async function main() {
  const [, , path] = process.argv;
  if (path === undefined || process.argv.length !== 3) {
    console.error("Usage: npm run check:fields -- <review.json>");
    return 2;
  }
  const runner = resolve(
    import.meta.dirname,
    "../../agents_sdk/agent_improvement/node_modules/promptfoo/dist/src/entrypoint.js",
  );
  if (!statSync(runner, { throwIfNoEntry: false })?.isFile()) {
    console.error("Install the locked Promptfoo dependency as described in the README.");
    return 1;
  }

  // npm runs scripts in the package directory, even when invoked with --prefix.
  const input = resolve(process.env.INIT_CWD ?? process.cwd(), path);
  const config = buildConfig(JSON.parse(readFileSync(input, "utf8")));
  process.umask(0o077);
  using work = mkdtempDisposableSync(join(tmpdir(), "schemaflow-evals."));
  writeFileSync(join(work.path, "checks.json"), JSON.stringify(config));

  const child = spawn(process.execPath, [
    runner, "eval", "-c", "checks.json", "-o", "report.json",
    "--no-cache", "--no-write", "--no-table", "--no-share", "--no-progress-bar",
  ], {
    cwd: work.path,
    stdio: "inherit",
    env: {
      PATH: process.env.PATH,
      HOME: work.path,
      CI: "1",
      PROMPTFOO_CONFIG_DIR: work.path,
      PROMPTFOO_DISABLE_TELEMETRY: "true",
      PROMPTFOO_DISABLE_UPDATE: "true",
      PROMPTFOO_DISABLE_SHARING: "true",
      PROMPTFOO_DISABLE_TEMPLATE_ENV_VARS: "true",
    },
  });
  // Remember the interruption even if Promptfoo handles the signal and exits normally.
  let interrupted: NodeJS.Signals | undefined;
  function forward(signal: NodeJS.Signals) {
    interrupted ??= signal;
    child.kill(signal);
  }
  process.on("SIGINT", forward);
  process.on("SIGTERM", forward);
  try {
    await once(child, "close");
  } finally {
    process.off("SIGINT", forward);
    process.off("SIGTERM", forward);
  }
  const signal = interrupted ?? child.signalCode;
  if (signal) return signal;
  if (child.exitCode !== 0) return child.exitCode ?? 1;

  const results: unknown = JSON.parse(readFileSync(join(work.path, "report.json"), "utf8"));
  if (!validResults(results)) throw new Error("Expected five passing local checks.");
  return 0;
}

// Re-raise the signal only after main has disposed of the working directory.
const result = await main();
if (typeof result === "number") process.exitCode = result;
else process.kill(process.pid, result);
