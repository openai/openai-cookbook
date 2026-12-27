import type { AssertionValueFunctionContext, GradingResult } from "promptfoo";
import { isObject } from "./agent-evaluation-cases.ts";

function check(pass: boolean, reason: string): GradingResult {
  return { pass, score: pass ? 1 : 0, reason };
}

const AIRPORT_CODE = /^[A-Z]{3}$/;
const TRAVEL_DATE = /^\d{4}-\d{2}-\d{2}$/;
const LOCAL_TIME = /^\d{2}:\d{2}$/;

function isExecutionMode(value: unknown) {
  return value === "local" || value === "deployed";
}

function hasExactKeys(
  value: unknown,
  requiredKeys: string[],
  optionalKeys: string[] = [],
): value is Record<string, unknown> {
  if (!isObject(value)) {
    return false;
  }
  const allowedKeys = new Set([...requiredKeys, ...optionalKeys]);
  const actualKeys = Object.keys(value);
  return (
    requiredKeys.every((key) => Object.hasOwn(value, key))
    && actualKeys.every((key) => allowedKeys.has(key))
  );
}

function isNonEmptyString(value: unknown) {
  return typeof value === "string" && value.length > 0;
}

function matchesTrace(trace: unknown) {
  if (trace === undefined) {
    return true;
  }
  const keys = ["traceId", "requestId", "runtimeSessionId", "invocationId"];
  return (
    hasExactKeys(trace, [], keys)
    && Object.values(trace).every(isNonEmptyString)
  );
}

function matchesPattern(value: unknown, pattern: RegExp) {
  return typeof value === "string" && pattern.test(value);
}

function matchesFlight(flight: unknown) {
  return (
    hasExactKeys(flight, [
      "flightNumber",
      "origin",
      "destination",
      "travelDate",
      "departTime",
      "arriveTime",
      "fareUsd",
    ])
    && isNonEmptyString(flight.flightNumber)
    && matchesPattern(flight.origin, AIRPORT_CODE)
    && matchesPattern(flight.destination, AIRPORT_CODE)
    && matchesPattern(flight.travelDate, TRAVEL_DATE)
    && matchesPattern(flight.departTime, LOCAL_TIME)
    && matchesPattern(flight.arriveTime, LOCAL_TIME)
    && typeof flight.fareUsd === "number"
    && Number.isInteger(flight.fareUsd)
    && flight.fareUsd >= 0
  );
}

function matchesTripStatus(flight: unknown) {
  return (
    hasExactKeys(flight, [
      "flightNumber",
      "origin",
      "destination",
      "travelDate",
      "status",
      "summary",
    ])
    && isNonEmptyString(flight.flightNumber)
    && matchesPattern(flight.origin, AIRPORT_CODE)
    && matchesPattern(flight.destination, AIRPORT_CODE)
    && matchesPattern(flight.travelDate, TRAVEL_DATE)
    && isNonEmptyString(flight.status)
    && isNonEmptyString(flight.summary)
  );
}

function matchesRuntimeResponse(
  output: unknown,
  expectedAction: unknown,
  expectedExecutionMode: unknown,
) {
  if (
    !hasExactKeys(
      output,
      ["provider", "executionMode", "action", "data"],
      ["trace"],
    )
    || output.provider !== "agentcore-runtime"
    || !isExecutionMode(output.executionMode)
    || output.executionMode !== expectedExecutionMode
    || output.action !== expectedAction
    || !matchesTrace(output.trace)
  ) {
    return false;
  }

  if (expectedAction === "search_flights") {
    return (
      hasExactKeys(output.data, ["flights", "summary"])
      && Array.isArray(output.data.flights)
      && output.data.flights.every(matchesFlight)
      && isNonEmptyString(output.data.summary)
    );
  }
  if (expectedAction === "get_upcoming_status" || expectedAction === "get_live_status") {
    return (
      hasExactKeys(output.data, ["flight"])
      && matchesTripStatus(output.data.flight)
    );
  }
  return false;
}

export default function checkRuntimeContract(
  rawOutput: unknown,
  context: Pick<AssertionValueFunctionContext, "vars">,
): GradingResult {
  const expectedValid = context.vars.expected_contract_valid !== false;
  let output = rawOutput;
  if (typeof output === "string") {
    try {
      output = JSON.parse(output);
    } catch {
      return {
        pass: !expectedValid,
        score: expectedValid ? 0 : 1,
        reason: expectedValid
          ? "Runtime contract mismatch: output is not valid JSON"
          : "Rejected as expected: output is not valid JSON",
      };
    }
  }

  if (!isObject(output)) {
    return {
      pass: !expectedValid,
      score: expectedValid ? 0 : 1,
      reason: expectedValid
        ? "Runtime contract mismatch: output must be a JSON object"
        : "Rejected as expected: output must be a JSON object",
    };
  }

  const expectedProvider = context.vars.expected_provider;
  const expectedExecutionMode = context.vars.expected_execution_mode;
  const expectedAction = context.vars.expected_action;
  const components = [
    check(
      output.provider === expectedProvider,
      `provider ${output.provider === expectedProvider ? "matches" : "does not match"} ${expectedProvider}`,
    ),
    check(
      output.executionMode === expectedExecutionMode,
      `executionMode ${
        output.executionMode === expectedExecutionMode ? "matches" : "does not match"
      } ${expectedExecutionMode}`,
    ),
    check(
      isExecutionMode(output.executionMode),
      "executionMode must be local or deployed",
    ),
    check(
      output.action === expectedAction,
      `action ${output.action === expectedAction ? "matches" : "does not match"} ${expectedAction}`,
    ),
    check(
      isObject(output.data),
      "output.data must be a JSON object",
    ),
    check(
      matchesRuntimeResponse(output, expectedAction, expectedExecutionMode),
      `${expectedAction} must match the strict Runtime response schema`,
    ),
  ];

  const failedReasons = components
    .filter((component) => !component.pass)
    .map((component) => component.reason);
  const contractValid = failedReasons.length === 0;
  const pass = contractValid === expectedValid;

  return {
    pass,
    score: pass ? 1 : 0,
    reason: expectedValid
      ? contractValid
        ? "Runtime contract matches"
        : `Runtime contract mismatch: ${failedReasons.join("; ")}`
      : contractValid
        ? "Expected the runtime contract to be rejected, but it matched"
        : `Rejected as expected: ${failedReasons.join("; ")}`,
    ...(expectedValid ? { componentResults: components } : {}),
  };
}
