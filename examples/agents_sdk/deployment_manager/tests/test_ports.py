"""Exercise new ports and upgrades from state written before range checks."""

import json
import unittest
from pathlib import Path
from runpy import run_module
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pydantic import ValidationError

from app.models import CreateDeploymentRequest, Deployment, Project
from app.store import Store
from app.trace_store import TraceStore

TARGETS = ("local-process", "local-docker")


class PortTests(unittest.TestCase):
    def test_model_bounds_and_defaults(self):
        for model, fields, default in (
            (CreateDeploymentRequest, {"project_id": "p"}, None),
            (Project, {"id": "p", "name": "demo", "path": "."}, 8421),
            (
                Deployment,
                {
                    "id": "d",
                    "project_id": "p",
                    "name": "demo",
                    "target": "local-process",
                },
                8421,
            ),
        ):
            with self.subTest(model=model):
                self.assertEqual(model.model_validate(fields).port, default)
            for port in (1, 65535, "443"):
                with self.subTest(model=model, port=port):
                    self.assertEqual(
                        model.model_validate({**fields, "port": port}).port, int(port)
                    )
            for port in (-1, 0, 65536, 70000, True, False, 1.5, "65536"):
                with (
                    self.subTest(model=model, port=port),
                    self.assertRaises(ValidationError),
                ):
                    model.model_validate({**fields, "port": port})


class PortRequestTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.store = Store(self.root / "store.json")
        traces = TraceStore(self.root / "traces.sqlite3")
        with (
            patch("app.store.Store", return_value=self.store),
            patch("app.trace_store.TraceStore", return_value=traces),
        ):
            self.manager = run_module("app.main")
        self.manager["STATE_ROOT"] = self.root
        self.client = self.manager["app"].test_client()

    def test_import_and_deployment_defaults(self):
        entry = self.root / "main.py"
        entry.write_text('port = int(os.environ.get("PORT", "9090"))')
        body = {"path": str(self.root)}
        project = self.client.post("/api/projects/import", json=body).json["project"]
        for settings in ({}, {"port": None}):
            response = self.client.post(
                "/api/deployments",
                json={
                    "project_id": project["id"],
                    "target": "local-process",
                    **settings,
                },
            )
            self.assertEqual(response.json["deployment"]["port"], 9090)

        before = self.store.path.read_bytes()
        for port in (-1, 0, 65536, 70000):
            with self.subTest(port=port):
                entry.write_text(f'port = int(os.environ.get("PORT", "{port}"))')
                response = self.client.post("/api/projects/import", json=body)
                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.is_json)
        for port in (0, -1, True, 65536):
            with self.subTest(override=port):
                response = self.client.post(
                    "/api/deployments", json={"project_id": project["id"], "port": port}
                )
                self.assertEqual(response.status_code, 400)
                self.assertTrue(response.is_json)
        self.assertEqual(self.store.path.read_bytes(), before)
        self.assertFalse((self.root / "Dockerfile").exists())

    def test_import_reads_only_literal_port_defaults(self):
        entry = self.root / "main.py"
        for expression, expected in (
            ('os.getenv("PORT", -1)', None),
            ('os.getenv("PORT", default=-1)', None),
            ('int(os.getenv("PORT", "-1"))\nother = os.getenv("PORT", "8080")', None),
            ('os.environ.get("PORT", 65_536)', None),
            ('os.getenv("PORT", "+65535")', 65535),
            ('os.environ.get("PORT", default_port)', 8421),
            ('os.getenv("PORT", ' + " " * 4096 + "default_port)", 8421),
        ):
            with self.subTest(expression=expression[:40]):
                entry.write_text(
                    '# os.getenv("PORT", "0")\n'
                    'raise AssertionError("do not execute imported code")\n'
                    f"port = {expression}\n"
                )
                result = self.client.post(
                    "/api/projects/import", json={"path": str(self.root)}
                )
                if expected is None:
                    self.assertEqual(result.status_code, 400)
                else:
                    self.assertEqual(result.json["project"]["port"], expected)

    def seed(self, *, project_port=8421, port=8421, target="local-process"):
        project = {
            "id": "p",
            "name": "demo",
            "path": str(self.root),
            "port": project_port,
            "run_command": ["python", "main.py"],
        }
        deployment = {
            "id": "d",
            "name": "demo",
            "project_id": "p",
            "target": target,
            "port": port,
        }
        self.store.path.write_text(
            json.dumps({"projects": {"p": project}, "deployments": {"d": deployment}})
        )

    def test_legacy_project_requires_an_explicit_valid_override(self):
        for target in TARGETS:
            for port in (0, 70000):
                self.seed(project_port=port)
                before = self.store.path.read_bytes()
                body = {"project_id": "p", "target": target}
                for settings in ({}, {"port": None}):
                    with self.subTest(target=target, port=port, settings=settings):
                        response = self.client.post(
                            "/api/deployments", json={**body, **settings}
                        )
                        self.assertEqual(response.status_code, 400)
                        self.assertTrue(response.is_json)
                        self.assertEqual(self.store.path.read_bytes(), before)
                override = self.client.post(
                    "/api/deployments", json={**body, "port": 65535}
                )
                self.assertEqual(override.json["deployment"]["port"], 65535)
                self.assertEqual(
                    self.client.get("/api/projects/p").json["project"]["port"], port
                )

    def test_legacy_port_does_not_relax_other_validation(self):
        self.seed(port=70000)
        data = json.loads(self.store.path.read_text())
        data["deployments"]["d"]["target"] = "unknown"
        self.store.path.write_text(json.dumps(data))
        with self.assertRaises(ValidationError) as error:
            self.store.get_deployment("d")
        self.assertEqual(error.exception.errors()[0]["loc"], ("target",))

    def test_legacy_deployment_can_be_inspected_and_removed_but_not_started(self):
        path = "/api/deployments/d"
        for target in TARGETS:
            for port in (-1, 0, 65536, 70000):
                with self.subTest(target=target, port=port):
                    self.seed(port=port, target=target)
                    listed = self.client.get("/api/deployments").json["deployments"]
                    self.assertEqual(listed[0]["port"], port)
                    self.assertEqual(
                        self.client.get(path).json["deployment"]["port"], port
                    )
                    before = self.store.path.read_bytes()
                    with patch("app.runner._port_is_open", return_value=True) as probe:
                        response = self.client.post(path + "/start")
                    probe.assert_not_called()
                    self.assertEqual(response.status_code, 400)
                    self.assertTrue(response.is_json)
                    self.assertEqual(self.store.path.read_bytes(), before)
                    self.assertEqual(self.client.post(path + "/stop").status_code, 200)
                    self.assertEqual(self.client.delete(path).status_code, 200)
                    self.assertEqual(self.store.list_deployments(), [])
