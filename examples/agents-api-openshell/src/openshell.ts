import { execFile } from "node:child_process";
import { lstat, mkdir, mkdtemp, opendir, rm } from "node:fs/promises";
import { join, posix, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { promisify } from "node:util";

const execFileAsync = promisify(execFile);
const exampleDirectory = fileURLToPath(new URL("../../", import.meta.url));
export const WORKSPACE = "/workspace";
export const IMAGE = "cookbook/agents-api-openshell:local";

export function workspacePath(input: string): string {
  if (!input || /[\x00-\x1f\x7f-\x9f\p{Cf}\\]/u.test(input) || input.split("/").includes("..")) {
    throw new Error("Provide a path inside /workspace without traversal segments.");
  }
  const path = posix.resolve(WORKSPACE, input);
  if (!path.startsWith(WORKSPACE + "/")) {
    throw new Error("Provide a file or directory inside /workspace.");
  }
  return path;
}

async function openshell(args: string[], timeout: number, injection = {}) {
  // Keep gateway selection and local authentication configuration, strip API credentials.
  const env = { ...process.env };
  for (const key of Object.keys(env)) {
    if (/^(OPENAI_|CODEX_|AGENTS_)/iu.test(key)) delete env[key];
  }
  // Rust debug output can include request details.
  delete env.RUST_LOG;
  delete env.RUST_BACKTRACE;
  return execFileAsync("openshell", ["--color", "never", ...args], {
    env: { ...env, ...injection },
    timeout,
    killSignal: "SIGKILL",
    maxBuffer: 1024 * 1024,
  });
}

// A directory transfer can contain links even when its source was inside
// /workspace. Inspect entries without following them before returning a path.
async function validateArtifact(path: string): Promise<void> {
  const stat = await lstat(path);
  if (stat.isFile() && stat.nlink === 1) return;
  if (!stat.isDirectory()) throw new Error("Unsafe artifact type.");

  for await (const entry of await opendir(path)) {
    if (entry.name.includes("\uFFFD")) throw new Error("Invalid filename.");
    await validateArtifact(join(path, entry.name));
  }
}

type SandboxPhase = "Pending" | "Provisioning" | "Ready" | "Stopped" | "Error" | "Completed" | "Unknown";

export class OpenShellSandbox {
  #deletionRequested = false;

  constructor(readonly name: string, private readonly run = openshell) {
    if (!/^[a-z0-9][a-z0-9-]*$/u.test(name)) throw new Error("Invalid sandbox name.");
  }

  get #label() {
    return "cookbook-run=" + this.name;
  }

  async create(environmentId: string, remoteUrl: string, executorKey: string) {
    await this.run([
      "sandbox", "create", "--name", this.name, "--label", this.#label, "--from", IMAGE,
      "--policy", join(exampleDirectory, "policy.yaml"), "--detach",
      "--no-auto-providers", "--timeout", "45",
      "--env-from", "CODEX_API_KEY", "--env-from", "AGENTS_ENVIRONMENT_ID",
      "--env-from", "AGENTS_REMOTE_URL", "--", "/opt/codex/bin/start-executor",
    ], 55_000, {
      CODEX_API_KEY: executorKey,
      AGENTS_ENVIRONMENT_ID: environmentId,
      AGENTS_REMOTE_URL: remoteUrl,
    });
  }

  async phase(): Promise<SandboxPhase> {
    const { stdout } = await this.run(["sandbox", "get", this.name, "-o", "json"], 7_000);
    const { phase } = JSON.parse(stdout);
    switch (phase) {
      case "Pending":
      case "Provisioning":
      case "Ready":
      case "Stopped":
      case "Error":
      case "Completed":
        return phase;
      default:
        return "Unknown";
    }
  }

  async logs(lines = 60) {
    const { stdout, stderr } = await this.run([
      "logs", this.name, "--source", "sandbox", "-n", String(lines),
    ], 12_000).catch(() => { throw new Error("Could not read sandbox logs."); });
    return stdout + stderr;
  }

  async download(path: string, root = resolve("downloads")) {
    const remotePath = workspacePath(path);
    await mkdir(root, { recursive: true, mode: 0o700 });
    if (!(await lstat(root)).isDirectory()) throw new Error("Use a local directory for downloads.");
    const directory = await mkdtemp(join(root, this.name + "-"));
    // A *missing* destination names the file or directory itself. Passing
    // the existing parent would flatten directories and rename aliases.
    const destination = join(directory, posix.basename(remotePath));
    try {
      await this.run(["sandbox", "download", this.name, remotePath, destination], 30_000);
      await validateArtifact(destination);
      return { directory, path: destination };
    } catch {
      await rm(directory, { recursive: true, force: true });
      throw new Error("Download failed. Check the path, sandbox, and file types. Links are not supported.");
    }
  }

  async delete() {
    if (!this.#deletionRequested) {
      await this.run(["sandbox", "delete", this.name], 10_000);
      this.#deletionRequested = true;
    }
    // OpenShell 0.1.9 also exits zero for "deletion accepted". On retry,
    // poll the unique run label instead of deleting by name a second time.
    const { stdout } = await this.run([
      "sandbox", "list", "--selector", this.#label, "-o", "json",
    ], 5_000);
    const page = JSON.parse(stdout);
    if (!Array.isArray(page.sandboxes) || page.sandboxes.length || page.next_page_token !== "") {
      throw new Error("Sandbox deletion is still pending.");
    }
  }
}
