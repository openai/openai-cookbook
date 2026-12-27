"""Inspect example app source without running it or reading credentials."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent

from app.project_inspector import inspect_project


class EnvironmentTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))

    def inspect(self, source):
        (self.root / "main.py").write_text(dedent(source), encoding="utf-8")
        return inspect_project(str(self.root))

    def test_literal_reads_across_entrypoints(self):
        (self.root / "my_agent.py").write_text(
            'import os\nreturn_value = os.environ["SERVICE_TOKEN"]\n'
            'region = os.environ["SERVICE_REGION"]\n'
        )
        (self.root / "unrelated.py").write_text('import os\nos.environ["OTHER"]')
        project = self.inspect("""
            import os
            raise AssertionError("must not run")
            token = os.environ [
                'SERVICE_TOKEN'  # supplied at startup
            ]
            if os.environ["MODE"] == "test":
                os.environ["PATH_SUFFIX"] += "/test"
            os.environ["OUTPUT"] = os.environ["INPUT"]
        """)
        self.assertEqual(
            project.required_env,
            ["INPUT", "MODE", "PATH_SUFFIX", "SERVICE_REGION", "SERVICE_TOKEN"],
        )

    def test_writes_and_deletions_are_not_reads(self):
        project = self.inspect("""
            import os
            if "DEFAULT" not in os.environ:
                os.environ["DEFAULT"] = "safe"
            (os.environ["LOCAL"]) = "safe"
            os.environ["BATCH"], other = pair
            os.environ["ANNOTATED"]: str = "safe"
            for os.environ["LOOP"] in items:
                pass
            if "OLD" in os.environ:
                del os.environ["OLD"]
        """)
        self.assertEqual(project.required_env, [])

    def test_only_literal_keys_on_the_environment(self):
        project = self.inspect("""
            '''Example: os.environ["DOC_TOKEN"]'''
            import os
            # os.getenv("OLD_TOKEN")
            example = 'os.environ.get("SECRET")'
            text = "OPENAI_API_KEY"
            other = obj.os.environ["OTHER"], myos.environ["OTHER"]
            dynamic = os.environ[key], os.getenv(f"KEY_{suffix}")
            invalid = os.environ["A=B"], os.environ[b"BYTES"]
            live = f"region: {os.environ['REGION']}"
        """)
        self.assertEqual(project.required_env, ["REGION"])

    def test_getters_and_manager_filters(self):
        project = self.inspect("""
            import os
            port = int(os.getenv("PORT", default=9090))
            value = os.environ.get("REGION", "us")
            secret = os.environ.__getitem__("TOKEN")
            api_key = os.getenv("OPENAI_API_KEY")
            host = os.environ["HOST"]
            backend = os.environ["SANDBOX_BACKEND"]
            image = os.getenv("SANDBOX_IMAGE")
            deployment = os.environ["AGENTS_SDK_DEPLOYMENT_ID"]
            project = os.getenv("AGENTS_SDK_PROJECT")
        """)
        self.assertEqual(project.required_env, ["OPENAI_API_KEY", "REGION", "TOKEN"])
        self.assertEqual(
            project.optional_env, ["HOST", "PORT", "SANDBOX_BACKEND", "SANDBOX_IMAGE"]
        )
        self.assertEqual(project.port, 9090)

    def test_import_aliases_are_local_to_their_scope_and_file(self):
        (self.root / "agent.py").write_text('env["NOT_IMPORTED"]\n')
        project = self.inspect("""
            import os as system
            from os import environ as env, getenv as read
            def run():
                from os import environ
                return environ["A"], system.environ["B"], env.get("C"), read("D")
            value = environ["NOT_IN_SCOPE"]
        """)
        self.assertEqual(project.required_env, ["A", "B", "C", "D"])

    def test_function_annotations_use_enclosing_bindings(self):
        project = self.inspect("""
            import os
            from typing import Annotated

            def serve(
                key: os.environ.__getitem__("SERVICE_TOKEN"),
                /,
                os: Annotated[str, os.getenv("REGION")],
                *args: os.environ["ARGS"],
                option: os.getenv("OPTION"),
                **kwargs: os.environ.get("KWARGS"),
            ) -> os.getenv("RESULT"):
                return os.environ["SHADOWED"]
        """)
        self.assertEqual(
            project.required_env,
            ["ARGS", "KWARGS", "OPTION", "REGION", "RESULT", "SERVICE_TOKEN"],
        )

    def test_deferred_annotations_use_class_aliases_and_skip_strings(self):
        project = self.inspect("""
            from __future__ import annotations

            class Service:
                from os import environ as env

                async def read(self, key: env["KEY"]) -> env["RESULT"]:
                    return env["NOT_IN_METHOD_SCOPE"]

                def quoted(self, x: 'os.getenv("EXAMPLE")'): pass
        """)
        self.assertEqual(project.required_env, ["KEY", "RESULT"])

    def test_shadowed_names_do_not_request_host_values(self):
        project = self.inspect("""
            import os
            from os import environ as env
            def f(os, value=env["REAL"]):
                return os.environ["PARAM"]
            def g():
                env = {}
                return env.get("LOCAL")
            def h():
                import other as os
                return os.getenv("OTHER")
            rows = [os.environ["ITEM"] for os in records]
            read = os.environ["LIVE"]
        """)
        self.assertEqual(project.required_env, ["LIVE", "REAL"])

    def test_nested_scopes_and_comprehension_bindings(self):
        project = self.inspect("""
            import os.path
            from os import environ as env
            class Demo:
                env = {}
                data = env.get("CLASS")
                def read(self):
                    return env["METHOD"]
            values = [env["ITEM"] for env in os.environ["ROWS"]]
            other = (lambda os: os.getenv("LAMBDA"))(client)
            async def load():
                return os.environ.get(key="ASYNC")
        """)
        self.assertEqual(project.required_env, ["ASYNC", "METHOD", "ROWS"])

    def test_ambiguous_bindings_are_skipped(self):
        project = self.inspect("""
            import os
            from os import environ
            if use_mock:
                environ = fake
            data = environ["MOCK"]
            values = [(os := record) for record in records]
            other = os.environ["REBOUND"]
        """)
        self.assertEqual(project.required_env, [])

    def test_syntax_error_is_isolated_to_one_file(self):
        (self.root / "agent.py").write_text('import os\nos.environ["VALID"]')
        project = self.inspect('import os\nos.getenv("INVALID")\nif (')
        self.assertEqual(project.required_env, ["VALID"])
