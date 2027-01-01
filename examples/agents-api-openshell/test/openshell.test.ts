import assert from "node:assert/strict";
import { link, lstat, mkdir, mkdtemp, readdir, readFile, rm, symlink, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import test, { type TestContext } from "node:test";
import { OpenShellSandbox, workspacePath } from "../src/openshell.js";

async function fixture(t: TestContext, transfer: (dest: string) => Promise<void>) {
  const root = await mkdtemp(join(tmpdir(), "openshell-test-"));
  t.after(() => rm(root, { recursive: true, force: true }));
  const sandbox = new OpenShellSandbox("agent-test", async (args) => {
    const [command, action, name, source, dest] = args;
    assert.equal(args.length, 5);
    assert.deepEqual([command, action, name], ["sandbox", "download", "agent-test"]);
    assert.ok(dest && source?.startsWith("/workspace/"));
    assert.equal(dirname(dirname(dest)), root);
    assert.equal((await lstat(dirname(dest))).mode & 0o077, 0);
    await assert.rejects(lstat(dest), { code: "ENOENT" });
    await transfer(dest);
    return { stdout: "", stderr: "" };
  });
  return { root, sandbox };
}

test("keeps literal filenames, nested directories and separate destinations for repeated downloads", async (t) => {
  const name = "a $(echo b); 'file'";
  const { root, sandbox } = await fixture(t, async (dest) => {
    await mkdir(dest);
    await writeFile(join(dest, name), "hello");
  });
  const first = await sandbox.download(name, root);
  const second = await sandbox.download(name, root);
  assert.notEqual(first.directory, second.directory);
  assert.equal(second.path, join(second.directory, name));
  assert.equal(await readFile(join(second.path, name), "utf8"), "hello");
});

test("returns a regular file under the requested name", async (t) => {
  const { root, sandbox } = await fixture(t, (dest) => writeFile(dest, "test"));
  const result = await sandbox.download("outputs/alias.txt", root);
  assert.equal(await readFile(join(result.directory, "alias.txt"), "utf8"), "test");
});

for (const kind of ["link", "nested link", "hard link", "missing", "partial"]) {
  test("discards an unsafe or incomplete transfer (" + kind + ")", async (t) => {
    let reached = false;
    const { sandbox, root } = await fixture(t, async (dest) => {
      const marker = join(root, "marker");
      if (kind === "link") await symlink(marker, dest);
      if (kind === "nested link") {
        await mkdir(dest);
        await symlink(marker, join(dest, "file"));
      }
      if (kind === "hard link") await link(marker, dest);
      if (kind === "partial") await writeFile(dest, "partial");
      reached = true;
      if (kind === "partial") throw new Error("private gateway diagnostics");
    });
    await writeFile(join(root, "marker"), "unchanged");
    await assert.rejects(sandbox.download("file", root), /^Error: Download failed\./);
    assert.ok(reached);
    assert.deepEqual(await readdir(root), ["marker"]);
    assert.equal(await readFile(join(root, "marker"), "utf8"), "unchanged");
  });
}

test("rejects deceptive workspace paths and symlinked download directories", async (t) => {
  for (const path of ["a\\b", "a/../b", "/workspace", "file\u202Etxt", "a\nb"]) {
    assert.throws(() => workspacePath(path));
  }
  const { root, sandbox } = await fixture(t, async () => assert.fail());
  const alias = join(root, "downloads");
  await symlink(root, alias);
  await assert.rejects(sandbox.download("file", alias), /local directory/);
});

test("passes credentials by environment and confirms deletion using the creation label", async () => {
  const actions: string[] = [];
  let selector = "";
  const pages: unknown[] = [];
  const sandbox = new OpenShellSandbox("agent-test", async (args, _timeout, injection) => {
    const action = args[1]!;
    actions.push(action);
    if (action === "create") {
      assert.deepEqual(injection, {
        CODEX_API_KEY: "executor-secret", AGENTS_ENVIRONMENT_ID: "env", AGENTS_REMOTE_URL: "remote-secret",
      });
      assert.ok(!args.join(" ").includes("secret"));
      selector = args[args.indexOf("--label") + 1]!;
      assert.match(selector, /^cookbook-run=[0-9a-f-]{36}$/u);
      const owned = { name: "agent-test", labels: { "cookbook-run": selector.split("=")[1] } };
      const present = { sandboxes: [owned], next_page_token: "" };
      pages.push(present, present, { sandboxes: [], next_page_token: "another-page" }, {},
        { sandboxes: [], next_page_token: "" });
    }
    if (action === "list") {
      assert.equal(args[args.indexOf("--selector") + 1], selector);
      return { stdout: JSON.stringify(pages.shift()), stderr: "" };
    }
    return { stdout: "", stderr: "" };
  });
  await sandbox.create("env", "remote-secret", "executor-secret");
  await assert.rejects(sandbox.delete(), /pending/);
  for (let i = 0; i < 2; i++) await assert.rejects(sandbox.delete(), /Incomplete/);
  await sandbox.delete();
  assert.deepEqual(actions, ["create", "list", "delete", "list", "list", "list", "list"]);
});

test("keeps raw gateway diagnostics out of failed log requests", async () => {
  const sandbox = new OpenShellSandbox("agent-test", async () => {
    throw new Error("sensitive diagnostic");
  });
  await assert.rejects(sandbox.logs(), { message: "Could not read sandbox logs." });
});

test("fits OpenShell's Docker name limit and keeps ownership independent of the name", () => {
  const sandbox = new OpenShellSandbox();
  assert.match(sandbox.name, /^os-[a-f0-9]{16}$/u);
  assert.throws(() => new OpenShellSandbox("a".repeat(20)), /Invalid sandbox name/);
  const other = new OpenShellSandbox(sandbox.name);
  assert.notEqual(other.label, sandbox.label);
});

test("never deletes a sandbox with the wrong name or label after a failed create", async () => {
  for (const entry of [
    { name: "other", labels: {} }, { name: "agent-test", labels: { "cookbook-run": "other" } },
  ]) {
    const sandbox = new OpenShellSandbox("agent-test", async (args) => {
      if (args[1] === "create") throw new Error("name already in use");
      assert.equal(args[1], "list");
      return { stdout: JSON.stringify({ sandboxes: [entry], next_page_token: "" }), stderr: "" };
    });
    await assert.rejects(sandbox.create("env", "remote", "key"), /already in use/);
    await assert.rejects(sandbox.delete(), /ownership/);
  }
});
