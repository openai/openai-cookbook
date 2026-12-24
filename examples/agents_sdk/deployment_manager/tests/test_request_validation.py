"""Exercise project and deployment requests with a temporary manager store."""

import unittest
from pathlib import Path
from runpy import run_module
from tempfile import TemporaryDirectory
from unittest.mock import patch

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
