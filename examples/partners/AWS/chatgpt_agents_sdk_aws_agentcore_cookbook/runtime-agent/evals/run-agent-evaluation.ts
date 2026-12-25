import { spawnSync } from "node:child_process";
import { randomUUID } from "node:crypto";
import fs from "node:fs";
import path from "node:path";

import {
  allowedChildEnvironment,
  tracingModeFromEnvironment,
} from "./agents-sdk-provider.ts";

const RUNTIME_DIRECTORY = path.resolve(import.meta.dirname, "..");
const RESULTS_DIRECTORY = path.join(import.meta.dirname, "results");
const RUNNER_ENV_NAMES = [
  "PROMPTFOO_AGENT_EVALUATION_CASE_IDS",
  "PROMPTFOO_AGENT_EVALUATION_TIMEOUT_MS",
  "RUN_PROMPTFOO_AGENT_EVALUATION",
];

function buildResultPath(now = new Date(), id = randomUUID()) {
  const timestamp = now.toISOString().replace(/[:.]/g, "-");
  return path.join(
    RESULTS_DIRECTORY,
    `promptfoo-agent-${timestamp}-${id.slice(0, 8)}.json`,
  );
}

function buildRunnerEnvironment(env: NodeJS.ProcessEnv, configDirectory: string): NodeJS.ProcessEnv {
  const tracingMode = tracingModeFromEnvironment(env);
  const runnerEnv = allowedChildEnvironment(env);
  if (tracingMode === "aws") {
    delete runnerEnv.OPENAI_TRACE_API_KEY;
    delete runnerEnv.OPENAI_PROJECT_ID;
  }
  for (const name of RUNNER_ENV_NAMES) {
    if (env[name] !== undefined) {
      runnerEnv[name] = env[name];
    }
  }
  return {
    ...runnerEnv,
    COOKBOOK_TRACING_MODE: tracingMode,
    PROMPTFOO_CONFIG_DIR: configDirectory,
    PROMPTFOO_DISABLE_REMOTE_GENERATION: "true",
    PROMPTFOO_DISABLE_SHARING: "true",
    PROMPTFOO_DISABLE_TELEMETRY: "true",
    PROMPTFOO_DISABLE_UPDATE: "true",
    PROMPTFOO_DISABLE_WAL_MODE: "true",
  };
}

function main({ spawnImpl = spawnSync } = {}) {
  process.umask(0o077);
  fs.mkdirSync(RESULTS_DIRECTORY, { recursive: true, mode: 0o700 });
  const configDirectory = path.join(RESULTS_DIRECTORY, ".promptfoo");
  fs.mkdirSync(configDirectory, { recursive: true, mode: 0o700 });

  const outputPath = buildResultPath();
  const entrypoint = path.join(
    RUNTIME_DIRECTORY,
    "node_modules",
    "promptfoo",
    "dist",
    "src",
    "entrypoint.js",
  );
  const env = buildRunnerEnvironment(process.env, configDirectory);
  const result = spawnImpl(
    process.execPath,
    [
      entrypoint,
      "eval",
      "--config",
      "promptfooconfig.agent.ts",
      "--no-cache",
      "--no-share",
      "--no-write",
      "--max-concurrency",
      "1",
      "--no-progress-bar",
      "--output",
      outputPath,
    ],
    {
      cwd: RUNTIME_DIRECTORY,
      env,
      stdio: "inherit",
    },
  );
  if (result.error) {
    throw result.error;
  }
  if (result.status === 0) {
    console.log(`Saved private local evaluation report: ${outputPath}`);
  }
  return result.status ?? 1;
}

if (import.meta.main) {
  try {
    process.exitCode = main();
  } catch (error) {
    console.error(error instanceof Error ? error.message : String(error));
    process.exitCode = 1;
  }
}

export {
  RESULTS_DIRECTORY,
  buildRunnerEnvironment,
  buildResultPath,
  main,
};
