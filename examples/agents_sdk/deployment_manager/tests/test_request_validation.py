"""Exercise project and deployment requests with a temporary manager store."""

import subprocess
import unittest
from pathlib import Path
from runpy import run_module
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.models import Deployment
from app.store import Store


class RequestValidationTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.root / "store.json")
        # The manager creates both stores at import time. Leave local state alone.
        with (
            patch("app.store.Store", return_value=self.store),
            patch("app.trace_store.TraceStore"),
        ):
            self.client = run_module("app.main")["app"].test_client()

    def test_invalid_project_imports(self):
        for payload in ({}, {"path": []}, {"path": str(self.root / "missing")}):
            with self.subTest(payload=payload):
                response = self.client.post("/api/projects/import", json=payload)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    response.json,
                    {"detail": "Check the project path and project files."},
                )
        self.assertEqual(self.store.list_projects(), [])

    def test_invalid_deployment_settings(self):
        for payload in (
            {},
            {"project_id": "demo", "port": "invalid"},
            {"project_id": "demo", "target": "unknown"},
        ):
            with self.subTest(payload=payload):
                response = self.client.post("/api/deployments", json=payload)
                self.assertEqual(response.status_code, 400)
                self.assertEqual(
                    response.json,
                    {"detail": "Check the project ID and deployment settings."},
                )
        self.assertEqual(self.store.list_deployments(), [])

    def test_unknown_project_and_valid_local_deployment(self):
        missing = self.client.post("/api/deployments", json={"project_id": "unknown"})
        self.assertEqual(missing.status_code, 404)
        self.assertEqual(missing.json, {"detail": "project not found"})

        project = self.client.post(
            "/api/projects/import", json={"path": str(self.root)}
        )
        self.assertEqual(project.status_code, 200)
        project_id = project.json["project"]["id"]
        created = self.client.post(
            "/api/deployments",
            json={"project_id": project_id, "target": "local-process"},
        )
        self.assertEqual(created.status_code, 200)
        self.assertEqual(created.json["deployment"]["project_id"], project_id)

    def register_container(self):
        return self.store.upsert_deployment(
            Deployment(
                id="dep-demo",
                project_id="project",
                name="demo",
                target="local-docker",
                container_name="demo",
                container_id="a" * 64,
            )
        )

    def test_create_deployment_cannot_claim_an_existing_container(self):
        project = self.client.post(
            "/api/projects/import", json={"path": str(self.root)}
        )
        container_id = "a" * 64
        response = self.client.post(
            "/api/deployments",
            json={
                "project_id": project.json["project"]["id"],
                "name": container_id,
                "container_id": container_id,
                "container_name": "demo",
            },
        )
        self.assertEqual(response.status_code, 200)
        deployment = response.json["deployment"]
        self.assertIsNone(deployment["container_id"])
        self.assertIsNone(deployment["container_name"])
        with patch("subprocess.run") as run:
            logs = self.client.get(f"/api/containers/{container_id}/logs")
            self.assertEqual(logs.status_code, 404)
            run.assert_not_called()

    def test_container_logs_reject_untrusted_selectors_before_docker(self):
        deployment = self.register_container()
        for selector in (
            "demo",
            "-f",
            "%2D%2Dhelp",
            "a" * 12 + "%00",
            "a" * 64 + "%0A",
            "a" * 11,
            "a" * 13,
            "b" * 12,
            "b" * 64,
        ):
            with self.subTest(selector=selector), patch("subprocess.run") as run:
                response = self.client.get(f"/api/containers/{selector}/logs")
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json, {"detail": "container not found"})
                run.assert_not_called()

        # Never let Docker resolve an ambiguous prefix for us.
        deployment.id = "dep-second"
        deployment.container_id = "a" * 12 + "b" * 52
        self.store.upsert_deployment(deployment)
        with patch("subprocess.run") as run:
            response = self.client.get(f"/api/containers/{'a' * 12}/logs")
            self.assertEqual(response.status_code, 404)
            run.assert_not_called()

    def test_logs_require_a_stored_full_docker_id(self):
        deployment = self.register_container()
        for target, stored_id in (
            ("local-process", "a" * 64),
            ("local-docker", None),
            ("local-docker", "--help"),
            ("local-docker", "a" * 12),
            ("local-docker", "z" * 64),
        ):
            deployment.target = target
            deployment.container_id = stored_id
            self.store.upsert_deployment(deployment)
            with (
                self.subTest(target=target, stored_id=stored_id),
                patch("subprocess.run") as run,
            ):
                response = self.client.get(
                    f"/api/containers/{stored_id or 'demo'}/logs"
                )
                self.assertEqual(response.status_code, 404)
                fallback = self.client.get("/api/deployments/dep-demo/logs")
                self.assertEqual(fallback.data, b"")
                run.assert_not_called()

    def test_both_log_routes_read_only_the_verified_full_id(self):
        container_id = self.register_container().container_id
        owned = subprocess.CompletedProcess([], 0, container_id + "\n", "")
        logs = subprocess.CompletedProcess([], 0, "out\n", "err\n")
        for path, tail in (
            (f"containers/{container_id}", "200"),
            (f"containers/{container_id[:12]}", "200"),
            ("deployments/dep-demo", "500"),
        ):
            with (
                self.subTest(path=path),
                patch("subprocess.run", side_effect=[owned, logs, owned]) as run,
            ):
                response = self.client.get(f"/api/{path}/logs")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.mimetype, "text/plain")
                self.assertEqual(response.data, b"out\nerr\n")
                before, read, after = run.call_args_list
                self.assertEqual(before, after)
                self.assertEqual(
                    before.args[0],
                    [
                        "docker",
                        "ps",
                        "--all",
                        "--quiet",
                        "--no-trunc",
                        "--filter",
                        f"id={container_id}",
                        "--filter",
                        "label=agents-sdk.manager=true",
                        "--filter",
                        "label=agents-sdk.deployment-id=dep-demo",
                    ],
                )
                self.assertEqual(
                    read.args[0], ["docker", "logs", "--tail", tail, "--", container_id]
                )
                self.assertEqual(read.kwargs["timeout"], 5)

    def test_log_failures_never_return_unverified_output(self):
        deployment = self.register_container()
        log_path = self.root / "orchestrator.log"
        log_path.write_text("build log")
        deployment.log_path = str(log_path)
        self.store.upsert_deployment(deployment)
        owned = subprocess.CompletedProcess([], 0, deployment.container_id + "\n", "")
        missing = subprocess.CompletedProcess([], 0, "", "")
        failed = subprocess.CompletedProcess([], 1, "partial", "private error")
        for results in (
            [missing],
            [subprocess.CompletedProcess([], 0, "b" * 64, "")],
            [subprocess.CompletedProcess([], 1, owned.stdout, "failed")],
            [FileNotFoundError()],
            [owned, subprocess.TimeoutExpired("docker", 5)],
            [owned, failed],
            # The container was removed and Docker resolved its ID as a name.
            [owned, subprocess.CompletedProcess([], 0, "unrelated", ""), missing],
        ):
            with (
                self.subTest(results=results),
                patch("subprocess.run", side_effect=results * 2) as run,
            ):
                response = self.client.get(
                    f"/api/containers/{deployment.container_id}/logs"
                )
                self.assertEqual(response.status_code, 404)
                self.assertEqual(response.json, {"detail": "container not found"})
                fallback = self.client.get("/api/deployments/dep-demo/logs")
                self.assertEqual(fallback.data, b"build log")
                self.assertEqual(run.call_count, len(results) * 2)
