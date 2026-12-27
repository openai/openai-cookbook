import { readFileSync } from "node:fs";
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

const [, , command, path] = process.argv;
if (!path || (command !== "config" && command !== "verify")) {
  throw new Error("Usage: node check_fields.mts <config|verify> <report>");
}
const report: unknown = JSON.parse(readFileSync(path, "utf8"));
if (command === "config") {
  console.log(JSON.stringify(buildConfig(report)));
} else if (!validResults(report)) {
  throw new Error("Expected five passing local checks.");
}
