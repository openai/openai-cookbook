import type { EvaluateTestSuite } from "promptfoo";
import { loadEvaluationCases } from "./evals/agent-evaluation-cases.ts";

export default {
  description: "Offline flight Runtime response contract",
  prompts: ["{{observed_output}}"],
  providers: [{ id: "echo", label: "checked-in Runtime response fixture" }],
  sharing: false,
  writeLatestResults: true,
  tests: loadEvaluationCases().map((record) => ({
    description: record.case_id,
    vars: {
      observed_output: JSON.stringify(record.output),
      expected_provider: record.expected_provider,
      expected_execution_mode: record.expected_execution_mode,
      expected_action: record.expected_action,
      expected_contract_valid: record.expected_contract_valid !== false,
    },
    metadata: {
      case_id: record.case_id,
      expected_contract_valid: record.expected_contract_valid !== false,
    },
    assert: [
      {
        type: "javascript",
        metric: "runtime-contract",
        value: "file://evals/assert-runtime-contract.ts",
      },
    ],
  })),
} satisfies EvaluateTestSuite;
