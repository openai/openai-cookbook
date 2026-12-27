import fs from "node:fs";
import path from "node:path";
import { demoTravelDate, materializeDemoDate } from "../demo-date.ts";

const DEFAULT_FIXTURE_PATH = path.join(
  import.meta.dirname,
  "fixtures",
  "flight-status-results.jsonl",
);

export function isObject(value: unknown): value is Record<string, unknown> {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function parseCaseIds(rawCaseIds?: string) {
  if (!rawCaseIds || !rawCaseIds.trim()) {
    return [];
  }
  return [...new Set(rawCaseIds.split(",").map((value) => value.trim()).filter(Boolean))];
}

interface EvaluationCase {
  case_id: string;
  expected_provider: string;
  expected_action: string;
  expected_execution_mode: "local" | "deployed";
  expected_contract_valid?: boolean;
  output: Record<string, unknown>;
  aws_evaluation?: unknown;
}

interface RunnableCase extends EvaluationCase {
  output: Record<string, unknown> & { data: Record<string, unknown> };
  aws_evaluation: { request: Record<string, unknown> };
}

function validateCase(record: unknown, location: string): asserts record is EvaluationCase {
  if (!isObject(record) || typeof record.case_id !== "string") {
    throw new Error(`${location} has an invalid case_id`);
  }
  for (const field of ["expected_action", "expected_provider"]) {
    if (typeof record[field] !== "string") {
      throw new Error(`${location} is missing a valid ${field}`);
    }
  }
  if (!isObject(record.output)) {
    throw new Error(`${location} output must be a JSON object`);
  }
  if (record.expected_execution_mode !== "local" && record.expected_execution_mode !== "deployed") {
    throw new Error(`${location} has an invalid expected_execution_mode`);
  }
  if (
    record.expected_contract_valid !== undefined
    && typeof record.expected_contract_valid !== "boolean"
  ) {
    throw new Error(`${location} expected_contract_valid must be a boolean`);
  }
}

export function loadEvaluationCases(
  fixturePath = DEFAULT_FIXTURE_PATH,
  travelDate = demoTravelDate(),
) {
  const lines = fs.readFileSync(fixturePath, "utf8").split(/\r?\n/).filter(Boolean);
  if (lines.length === 0) {
    throw new Error(`${fixturePath} contains no evaluation cases`);
  }

  return lines.map((line, index) => {
    let record: unknown;
    try {
      record = materializeDemoDate(JSON.parse(line), travelDate);
    } catch (error) {
      throw new Error(`${fixturePath}:${index + 1} is not valid JSON`, { cause: error });
    }
    validateCase(record, `${fixturePath}:${index + 1}`);
    return record;
  });
}

function loadAgentEvaluationCases({
  fixturePath = DEFAULT_FIXTURE_PATH,
  caseIds = parseCaseIds(process.env.PROMPTFOO_AGENT_EVALUATION_CASE_IDS),
  travelDate = demoTravelDate(),
} = {}) {
  const records = loadEvaluationCases(fixturePath, travelDate);
  const seenCaseIds = new Set<string>();
  for (const [index, record] of records.entries()) {
    if (!/^[a-z0-9][a-z0-9-]{0,63}$/.test(record.case_id)) {
      throw new Error(`${fixturePath}:${index + 1} has an invalid case_id`);
    }
    if (seenCaseIds.has(record.case_id)) {
      throw new Error(`${fixturePath}:${index + 1} duplicates case_id ${record.case_id}`);
    }
    seenCaseIds.add(record.case_id);
  }

  const runnable = records.filter((record): record is RunnableCase => {
    if (!record.aws_evaluation) {
      return false;
    }
    if (record.expected_contract_valid === false) {
      throw new Error(`${record.case_id} cannot be both runnable and expected-invalid`);
    }
    if (record.expected_execution_mode !== "local") {
      throw new Error(`${record.case_id} actual-agent evaluation must use local mode`);
    }
    if (!isObject(record.aws_evaluation) || !isObject(record.aws_evaluation.request)) {
      throw new Error(`${record.case_id} is missing a runnable request`);
    }
    if (!isObject(record.output.data)) {
      throw new Error(`${record.case_id} canonical output.data must be a JSON object`);
    }
    const action = record.aws_evaluation.request.action;
    if (action !== record.expected_action || action !== record.output.action) {
      throw new Error(`${record.case_id} request and expected actions do not match`);
    }
    if (record.output.provider !== record.expected_provider) {
      throw new Error(`${record.case_id} expected providers do not match`);
    }
    if (record.output.executionMode !== record.expected_execution_mode) {
      throw new Error(`${record.case_id} expected execution modes do not match`);
    }
    return true;
  });

  const requestedIds = new Set(caseIds);
  const selected = requestedIds.size
    ? runnable.filter((record) => requestedIds.has(record.case_id))
    : runnable;
  const selectedIds = new Set(selected.map((record) => record.case_id));
  const unknownIds = [...requestedIds].filter((caseId) => !selectedIds.has(caseId));
  if (unknownIds.length) {
    throw new Error(`Unknown runnable evaluation case IDs: ${unknownIds.join(", ")}`);
  }
  if (selected.length === 0) {
    throw new Error("No runnable agent evaluation cases were selected");
  }
  return selected;
}

export {
  DEFAULT_FIXTURE_PATH,
  loadAgentEvaluationCases,
  parseCaseIds,
};
