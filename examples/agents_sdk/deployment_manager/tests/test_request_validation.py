"""Exercise project and deployment requests with a temporary manager store."""

import json
import subprocess
import unittest
from pathlib import Path
from runpy import run_module
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.models import Deployment, DeploymentError, Project
from app.runner import DEPLOYMENT_LOG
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
            self.manager = run_module("app.main")
        self.manager["STATE_ROOT"] = self.root
        self.client = self.manager["app"].test_client()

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

    def test_stop_and_delete_keep_exception_details_in_manager_logs(self):
        deployment = self.register_container()
        url = f"/api/deployments/{deployment.id}"
        for method, path in (("POST", url + "/stop"), ("DELETE", url)):
            with (
                self.subTest(method=method),
                self.assertLogs(self.client.application.logger, "ERROR") as logs,
                patch(
                    "app.runner._remove_managed_container",
                    side_effect=RuntimeError("private path\ninternal command"),
                ),
            ):
                response = self.client.open(path, method=method)
                self.assertEqual(response.status_code, 409)
                self.assertEqual(
                    response.json, {"detail": DeploymentError.CHANGE_FAILED}
                )
                self.assertIn("private path", logs.output[0])
                self.assertNotIn("private path", self.store.path.read_text())
                saved = self.client.get(url).json["deployment"]
                self.assertEqual(saved["status"], "failed")
                self.assertEqual(saved["container_id"], deployment.container_id)
                self.assertEqual(saved["error"], response.json["detail"])
                self.assertEqual(
                    self.client.get("/api/deployments").json["deployments"], [saved]
                )

    def test_unexpected_start_error_is_not_returned_or_stored(self):
        deployment = self.register_container()
        self.store.upsert_project(
            Project(id=deployment.project_id, name="demo", path=str(self.root))
        )
        for error in (
            RuntimeError("secret"),
            subprocess.TimeoutExpired(["docker", "secret"], 30),
        ):
            with (
                self.subTest(error=type(error)),
                self.assertLogs(self.client.application.logger, "ERROR") as logs,
                patch("app.runner._already_running", side_effect=error),
            ):
                response = self.client.post(f"/api/deployments/{deployment.id}/start")
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json["deployment"]["status"], "failed")
                self.assertEqual(
                    response.json["deployment"]["error"], DeploymentError.START_FAILED
                )
                self.assertNotIn("secret", self.store.path.read_text())
                self.assertNotIn("secret", logs.output[0])

    def test_legacy_exception_is_hidden_when_reading_a_deployment(self):
        deployment = self.register_container()
        url = f"/api/deployments/{deployment.id}"
        log_path = self.root / "deployments" / deployment.id / "orchestrator.log"
        log_path.parent.mkdir(parents=True)
        log_path.write_text("private exception")
        data = json.loads(self.store.path.read_text())
        data["deployments"][deployment.id].update(
            error="private exception",
            log_path=str(log_path),
            container_id=None,
            container_name=None,
            status="failed",
        )
        self.store.path.write_text(json.dumps(data))
        response = self.client.get(url)
        self.assertEqual(
            response.json["deployment"]["error"], DeploymentError.CHANGE_FAILED
        )
        self.assertNotIn("private exception", self.client.get("/api/deployments").text)
        self.assertEqual(self.client.get(url + "/logs").data, b"")
        self.assertEqual(self.client.post(url + "/stop").status_code, 200)
        self.assertEqual(self.client.get(url + "/logs").data, b"")
        self.assertEqual(log_path.read_text(), "private exception")

    def test_interrupted_legacy_retry_cannot_expose_an_old_log(self):
        deployment = self.register_container()
        url = f"/api/deployments/{deployment.id}/logs"
        path = self.root / "deployments" / deployment.id / "orchestrator.log"
        path.parent.mkdir(parents=True)
        path.write_text("private diagnostic")
        deployment.status = "stopped"
        deployment.log_path = str(path)
        deployment.container_id = None
        deployment.container_name = None
        for target in ("local-docker", "local-process"):
            with self.subTest(target=target):
                deployment.target = target
                self.store.upsert_deployment(deployment)
                self.assertEqual(self.client.get(url).data, b"")
        self.assertEqual(path.read_text(), "private diagnostic")

    def test_invalid_stored_ids_cannot_redirect_deployment_operations(self):
        deployment = self.create_docker_deployment()
        data = json.loads(self.store.path.read_text())
        record = data["deployments"][deployment["id"]]
        for key, stored_id in (
            (deployment["id"], "../../dist"),
            (deployment["id"], "dep-other"),
            ("..", ".."),
        ):
            with (
                self.subTest(key=key, stored_id=stored_id),
                patch("app.runner._docker_output") as docker,
            ):
                data["deployments"] = {key: {**record, "id": stored_id}}
                self.store.path.write_text(json.dumps(data))
                self.assertEqual(
                    self.client.get("/api/deployments").json["deployments"], []
                )
                self.assertEqual(
                    self.client.post(f"/api/deployments/{key}/start").status_code, 404
                )
                docker.assert_not_called()

    def create_docker_deployment(self):
        project = self.client.post(
            "/api/projects/import", json={"path": str(self.root)}
        ).json["project"]
        return self.client.post(
            "/api/deployments", json={"project_id": project["id"], "name": "demo"}
        ).json["deployment"]

    def test_start_reports_a_container_conflict_without_removing_it(self):
        deployment = self.create_docker_deployment()
        results = [
            subprocess.CompletedProcess([], 0, "built", ""),
            subprocess.CompletedProcess([], 0, "b" * 64, ""),
            subprocess.CompletedProcess([], 0, "", ""),
        ]
        with (
            patch("app.runner._port_is_open", return_value=False),
            patch("app.runner._docker_output", side_effect=results) as docker,
        ):
            response = self.client.post(f"/api/deployments/{deployment['id']}/start")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["deployment"]["status"], "failed")
        self.assertEqual(
            response.json["deployment"]["error"], DeploymentError.CONTAINER_CONFLICT
        )
        self.assertEqual(
            [item.args[0][0] for item in docker.call_args_list], ["build", "ps", "ps"]
        )

    def test_failed_docker_commands_keep_diagnostics_local_across_retries(self):
        deployment = self.create_docker_deployment()
        url = f"/api/deployments/{deployment['id']}"
        ok = subprocess.CompletedProcess([], 0, "", "")
        failure = subprocess.CompletedProcess([], 1, "", "PRIVATE_BUILD")
        run_failure = subprocess.CompletedProcess(
            ["docker", "run", "-e", "TOKEN=PRIVATE_ARGUMENT"],
            125,
            "PRIVATE_OUTPUT\n",
            "invalid mount: PRIVATE_PATH",
        )
        for results, summary in (
            ([failure], DeploymentError.BUILD_FAILED),
            ([ok, ok, run_failure, ok], DeploymentError.RUN_FAILED_WITH_LOG),
            ([failure], DeploymentError.BUILD_FAILED),
        ):
            with (
                self.subTest(summary=summary),
                patch("app.runner._port_is_open", return_value=False),
                patch("app.runner._docker_output", side_effect=results),
            ):
                response = self.client.post(url + "/start")
                self.assertEqual(response.json["deployment"]["error"], summary)
                self.assertNotIn("PRIVATE_", response.text)
                self.assertNotIn("PRIVATE_", self.store.path.read_text())
                self.assertNotIn("PRIVATE_", self.client.get(url + "/logs").text)
        run_dir = self.root / "deployments" / deployment["id"]
        self.assertEqual((run_dir / "build.log").read_text(), failure.stderr)
        run_log = run_dir / "run.log"
        self.assertEqual(run_log.read_text(), run_failure.stdout + run_failure.stderr)
        self.assertNotIn("PRIVATE_", (run_dir / DEPLOYMENT_LOG).read_text())

    def test_frontend_cannot_serve_manager_logs_or_state(self):
        dist = self.root / "dist"
        dist.mkdir()
        index = dist / "index.html"
        index.write_text("app")
        (dist / "asset.js").write_text("asset")
        self.manager.update(DIST_DIR=dist, INDEX_PATH=index)
        (self.root / "manager.log").write_text("private exception")
        self.register_container()

        for path in ("/%2e%2e/manager.log", "/..%2fstore.json"):
            self.assertEqual(self.client.get(path).status_code, 404)
        for path, content in (("/asset.js", b"asset"), ("/deployments", b"app")):
            with self.client.get(path) as response:
                self.assertEqual(response.data, content)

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

    def test_saved_log_path_cannot_redirect_to_manager_files(self):
        deployment = self.register_container()
        deployment.container_id = None
        url = f"/api/deployments/{deployment.id}/logs"
        manager_log = self.root / "manager.log"
        manager_log.write_text("private exception")
        deployment.log_path = str(manager_log)
        self.store.upsert_deployment(deployment)
        self.assertEqual(self.client.get(url).data, b"")

        path = self.root / "deployments" / deployment.id / DEPLOYMENT_LOG
        path.parent.mkdir(parents=True)
        path.symlink_to(manager_log)
        deployment.log_path = str(path)
        self.store.upsert_deployment(deployment)
        self.assertEqual(self.client.get(url).data, b"")

    def test_log_failures_never_return_unverified_output(self):
        deployment = self.register_container()
        log_path = self.root / "deployments" / deployment.id / DEPLOYMENT_LOG
        log_path.parent.mkdir(parents=True)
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
