from __future__ import annotations

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.local_deploy import api_ok, main  # noqa: E402


class DeploymentTimeoutTests(unittest.TestCase):
    def test_only_start_uses_the_long_request_timeout(self):
        with (
            patch.object(sys, "argv", ["local_deploy.py"]),
            patch("scripts.local_deploy.print_layout"),
            patch("scripts.local_deploy.api_ok", return_value=True),
            patch(
                "scripts.local_deploy.request",
                side_effect=[
                    b'{"project":{"id":"p"}}',
                    b'{"deployments":[]}',
                    b'{"deployment":{"id":"d"}}',
                    b'{"deployment":{"status":"failed","error":"startup timed out"}}',
                ],
            ) as send,
            self.assertRaisesRegex(SystemExit, "startup timed out"),
        ):
            main()
        self.assertEqual(send.call_args_list[0].kwargs["timeout"], 10)
        self.assertTrue(send.call_args.args[0].endswith("/deployments/d/start"))
        self.assertGreaterEqual(send.call_args.kwargs["timeout"], 300)


class ManagerHealthProbeTests(unittest.TestCase):
    @patch("scripts.local_deploy.request", return_value=b'{"ok":"true"}')
    def test_api_ok_uses_short_probe_timeout(self, request_mock) -> None:
        self.assertTrue(api_ok("http://127.0.0.1:8732"))
        request_mock.assert_called_once_with(
            "http://127.0.0.1:8732/api/health", timeout=1
        )

    @patch("scripts.local_deploy.request", side_effect=TimeoutError)
    def test_api_ok_returns_false_on_timeout(self, _request_mock) -> None:
        self.assertFalse(api_ok("http://127.0.0.1:8732"))

    @patch("scripts.local_deploy.request", return_value=b"not-json")
    def test_api_ok_returns_false_on_invalid_json(self, _request_mock) -> None:
        self.assertFalse(api_ok("http://127.0.0.1:8732"))


if __name__ == "__main__":
    unittest.main()
