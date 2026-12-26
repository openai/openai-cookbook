"""Exercise the real stdio boundary and keep CI independent of hosted services."""

import contextlib
import errno
import io
import json
import os
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from codex_plugin import install, plugin_home, run_codex
from evaluate import main, standalone
from grading import CASES, HERE, grade
from server import GUIDANCE


def response(tool=None):
    return SimpleNamespace(
        status="completed", output=[tool] if tool else [], output_text="Done"
    )


def function(name, args):
    return SimpleNamespace(
        type="function_call",
        name=name,
        arguments=json.dumps(args),
        call_id=name,
        model_dump=lambda **kw: {"type": "function_call", "name": name},
    )


class ToolTests(unittest.IsolatedAsyncioTestCase):
    @contextlib.asynccontextmanager
    async def session(self, guided):
        args = ["-I", str(HERE / "server.py")]
        if guided:
            args.append("--guided")
        params = StdioServerParameters(command=sys.executable, args=args)
        async with stdio_client(params) as streams, ClientSession(*streams) as client:
            handshake = await client.initialize()
            self.assertEqual(handshake.instructions or "", GUIDANCE if guided else "")
            yield client

    async def test_real_server_through_responses_loop(self):
        api = SimpleNamespace(responses=AsyncMock())
        api.responses.create.side_effect = [
            response(
                function(
                    "resolve", {"indicators": [{"indicator": "unemployment rate"}]}
                )
            ),
            response(function("fetch_bls_data", {"series_ids": ["LNS14000000"]})),
            response(),
        ]
        case = CASES[0]
        async with self.session(False) as session:
            trace = await standalone(api, session, case["query"])
        self.assertEqual(grade(case, trace), "PASS")
        request = api.responses.create.await_args.kwargs
        self.assertEqual(
            request["input"][0], {"role": "user", "content": case["query"]}
        )
        self.assertEqual(request["input"][-1]["call_id"], "fetch_bls_data")
        self.assertFalse(request["store"])
        self.assertFalse(request["parallel_tool_calls"])

    async def test_guided_server_and_unknown_series(self):
        async with self.session(True) as session:
            result = await session.call_tool(
                "fetch_bls_data", {"series_ids": ["unknown"]}
            )
        self.assertEqual(result.structuredContent["data"][0]["error"], "unknown series")

    async def test_step_limit_and_incomplete_response(self):
        session = AsyncMock()
        session.list_tools.return_value = SimpleNamespace(
            tools=[
                SimpleNamespace(name=name, description="", inputSchema={})
                for name in ("resolve", "fetch_bls_data")
            ]
        )
        session.call_tool.return_value = SimpleNamespace(
            isError=False, structuredContent={}
        )
        api = SimpleNamespace(responses=AsyncMock())
        api.responses.create.return_value = response(function("resolve", {}))
        with self.assertRaisesRegex(RuntimeError, "limit"):
            await standalone(api, session, "test")
        self.assertEqual(api.responses.create.await_count, 5)
        api.responses.create.return_value = SimpleNamespace(status="incomplete")
        with self.assertRaisesRegex(RuntimeError, "Incomplete"):
            await standalone(api, session, "test")
        api.responses.create.return_value = response(function("resolve", {}))
        session.call_tool.return_value = SimpleNamespace(
            isError=True, structuredContent=None
        )
        with self.assertRaisesRegex(RuntimeError, "MCP"):
            await standalone(api, session, "test")


class EntryPointTests(unittest.TestCase):
    def test_default_uses_recordings_even_with_a_key(self):
        with (
            patch.dict(os.environ, OPENAI_API_KEY="unused"),
            patch.object(sys, "argv", ["evaluate.py"]),
            patch("evaluate.run_standalone") as api,
            patch("evaluate.run_codex") as cli,
            contextlib.redirect_stdout(io.StringIO()) as output,
        ):
            main()
        api.assert_not_called()
        cli.assert_not_called()
        self.assertIn("recorded codex 3/5", output.getvalue())

    def test_missing_key_and_abbreviated_live_switch(self):
        for arg in ("--live", "--li"):
            with (
                patch.dict(os.environ, OPENAI_API_KEY=""),
                patch.object(sys, "argv", ["evaluate.py", arg]),
                contextlib.redirect_stderr(io.StringIO()),
                self.assertRaises(SystemExit) as failure,
            ):
                main()
            self.assertEqual(failure.exception.code, 2)

    def test_plugin_install_only_copies_local_manifests(self):
        for guided in (False, True):
            with TemporaryDirectory() as d, patch("codex_plugin.subprocess.run") as run:
                run.return_value.returncode = 0
                env = install(Path(d), "codex", guided)
                self.assertEqual(set(env), {"HOME", "CODEX_HOME", "PATH"})
                self.assertEqual(env["CODEX_HOME"], d)
                local = json.loads(
                    (Path(d) / "marketplace/plugins/bls/.mcp.json").read_text(
                        encoding="utf-8"
                    )
                )
                config = local["mcpServers"]["bls-mcp"]
                self.assertEqual(config["command"], sys.executable)
                self.assertEqual(config["args"][:2], ["-I", str(HERE / "server.py")])
                self.assertEqual("--guided" in config["args"], guided)

    def test_codex_isolated_and_cleans_up_on_failure(self):
        with (
            patch.dict(os.environ, OPENAI_API_KEY="unused", UNRELATED="unused"),
            patch("codex_plugin.shutil.which", return_value="codex"),
            patch("codex_plugin.subprocess.run") as run,
        ):
            run.side_effect = [
                SimpleNamespace(returncode=0),
                SimpleNamespace(returncode=1),
            ]
            with self.assertRaises(RuntimeError):
                run_codex("test", False)
            command = run.call_args.args[0]
            self.assertIn("read-only", command)
            self.assertIn("--ephemeral", command)
            self.assertNotIn("UNRELATED", run.call_args.kwargs["env"])
            self.assertFalse(Path(run.call_args.kwargs["cwd"]).exists())

    def test_cleanup_retries_without_rerunning_codex(self):
        with (
            TemporaryDirectory() as folder,
            patch("codex_plugin.TemporaryDirectory") as create,
            patch("codex_plugin.time.sleep"),
            patch("codex_plugin.shutil.which", return_value="codex"),
            patch("codex_plugin.subprocess.run") as run,
            patch("codex_plugin.parse_events") as parse,
            patch.dict(os.environ, OPENAI_API_KEY="unused"),
        ):
            directory = create.return_value
            directory.name = folder
            directory.cleanup.side_effect = [OSError(errno.ENOTEMPTY, "busy"), None]
            run.return_value = SimpleNamespace(returncode=0, stdout="")
            self.assertIs(run_codex("test", False), parse.return_value)
            self.assertEqual(directory.cleanup.call_count, 2)
            self.assertEqual(
                [c.args[0][1] for c in run.call_args_list], ["plugin", "exec"]
            )

    def test_cleanup_surfaces_persistent_or_unrelated_errors(self):
        for code, attempts in ((errno.ENOTEMPTY, 4), (errno.EACCES, 1)):
            with (
                self.subTest(code=code),
                patch("codex_plugin.TemporaryDirectory") as create,
                patch("codex_plugin.time.sleep"),
            ):
                directory = create.return_value
                directory.name = "test-home"
                directory.cleanup.side_effect = OSError(code, "cleanup")
                with self.assertRaises(OSError) as failed, plugin_home():
                    pass
                self.assertEqual(failed.exception.errno, code)
                self.assertEqual(directory.cleanup.call_count, attempts)
