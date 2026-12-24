"""Compare the same local plugin with and without server guidance."""

import errno
import json
import os
import shutil
import subprocess
import sys
import time
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from grading import HERE, Trace, codex_trace

PLUGIN = "BLS@cookbook-plugins"
MODEL = "gpt-6-luna"


def install(home, cli, guided):
    market = home / "marketplace"
    for name in (
        ".agents/plugins/marketplace.json",
        "plugins/bls/.codex-plugin/plugin.json",
    ):
        target = market / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(HERE / "marketplace" / name, target)
    args = ["-I", str(HERE / "server.py")]
    if guided:
        args.append("--guided")
    config = {
        "mcpServers": {
            "bls-mcp": {
                "command": sys.executable,
                "args": args,
                "default_tools_approval_mode": "approve",
            }
        }
    }
    (market / "plugins/bls/.mcp.json").write_text(json.dumps(config), encoding="utf-8")
    (home / "config.toml").write_text(
        '[marketplaces.cookbook-plugins]\nsource_type = "local"\n'
        f"source = {json.dumps(str(market), ensure_ascii=False)}\n",
        encoding="utf-8",
    )
    env = {"HOME": str(home), "CODEX_HOME": str(home), "PATH": os.environ["PATH"]}
    result = subprocess.run(
        [cli, "plugin", "add", PLUGIN, "--json"],
        env=env,
        cwd=home,
        capture_output=True,
        timeout=45,
    )
    if result.returncode:
        raise RuntimeError("Local plugin installation failed.")
    return env


@contextmanager
def plugin_home():
    """Allow late CLI writes to finish without repeating a paid call."""
    directory = TemporaryDirectory()
    try:
        yield Path(directory.name)
    finally:
        for attempt in range(4):
            try:
                directory.cleanup()
                break
            except OSError as exc:
                if exc.errno != errno.ENOTEMPTY or attempt == 3:
                    raise
                time.sleep(0.1 * (attempt + 1))


def run_codex(query: str, guided: bool) -> Trace:
    cli = shutil.which("codex")
    if not cli:
        raise ValueError("Install Codex CLI.")
    cli = str(Path(cli).absolute())
    with plugin_home() as home:
        env = install(home, cli, guided)
        workspace = home / "task"
        workspace.mkdir()
        result = subprocess.run(
            [
                cli,
                "exec",
                "--model",
                MODEL,
                "--sandbox",
                "read-only",
                "--disable",
                "shell_tool",
                "--disable",
                "unified_exec",
                "--disable",
                "apps",
                "--no-subagents",
                "--web-search",
                "disabled",
                "--ephemeral",
                "--skip-git-repo-check",
                "--json",
                "-",
            ],
            input=f"[@BLS](plugin://{PLUGIN}) {query}",
            env={**env, "CODEX_API_KEY": os.environ["OPENAI_API_KEY"]},
            cwd=workspace,
            capture_output=True,
            encoding="utf-8",
            timeout=120,
        )
        if result.returncode:
            raise RuntimeError("Codex did not complete.")
        return parse_events(
            [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
        )


def parse_events(events: list[dict]) -> Trace:
    """Only completed tool calls and a final answer from a successful turn count."""
    if (
        not events
        or events[-1]["type"] != "turn.completed"
        or any(event["type"] in {"turn.failed", "error"} for event in events)
    ):
        raise RuntimeError("Incomplete Codex turn.")
    items = [event["item"] for event in events if event["type"] == "item.completed"]
    # Older clients may omit phase even for a progress message.
    # Only a message after the last tool call can finish the answer.
    answer = ""
    for item in items:
        if item["type"] == "mcp_tool_call":
            answer = ""
        elif item["type"] == "agent_message" and item.get("phase") in (
            None,
            "final_answer",
        ):
            answer = item["text"]
    if not answer.strip():
        raise RuntimeError("Missing final Codex message.")
    return codex_trace(items, answer)
