"""Offline startup, teardown and retry tests for both manager targets."""

import os
import signal
import subprocess
import sys
import unittest
from pathlib import Path
from runpy import run_module
from tempfile import TemporaryDirectory
from unittest.mock import Mock, call, patch

from app import runner
from app.models import Deployment, DeploymentError, Project
from app.project_inspector import inspect_project
from app.store import Store

CID = "a" * 64


def completed(stdout="", returncode=0):
    return subprocess.CompletedProcess(["docker"], returncode, stdout, "")


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.project = Project(
            id="p", name="demo", path=str(self.root), run_command=["demo"]
        )
        self.dep = Deployment(
            id="dep", project_id="p", name="demo", target="local-process"
        )
        self.port = self.enterContext(
            patch.object(runner, "_port_is_open", return_value=False)
        )
        self.health = self.enterContext(
            patch.object(runner, "_healthy", return_value=False)
        )
        # Advance time only on sleep. The preflight check never consumes a probe.
        self.clock = self.enterContext(patch.object(runner, "time"))
        self.clock.monotonic.return_value = 0
        self.clock.sleep.side_effect = self.advance
        self.enterContext(patch.object(runner, "STARTUP_TIMEOUT", 0.5))
        self.enterContext(patch.dict(runner._processes, clear=True))

    def advance(self, seconds):
        self.clock.monotonic.return_value += seconds

    def process(self):
        process = Mock(pid=1234)
        process.poll.return_value = None
        self.enterContext(patch.object(subprocess, "Popen", return_value=process))
        return process

    def docker(self, *results):
        self.dep.target = "local-docker"
        self.enterContext(
            patch.object(runner, "_container_is_running", return_value=True)
        )
        return self.enterContext(
            patch.object(
                runner,
                "_docker_output",
                side_effect=[
                    completed("build succeeded"),
                    completed(),
                    completed(CID),
                    *results,
                ],
            )
        )

    def test_port_conflict_never_launches_or_cleans_up(self):
        self.port.return_value = True
        with patch.object(subprocess, "Popen") as launch:
            for target, start in [
                ("local-process", runner.start_local_process),
                ("local-docker", runner.start_local_docker),
            ]:
                deployment = self.dep.model_copy(update={"target": target})
                with self.assertRaisesRegex(RuntimeError, "already in use"):
                    start(self.root, self.project, deployment)
            launch.assert_not_called()
            self.health.assert_not_called()

    def test_process_healthy_on_final_probe(self):
        self.process()
        self.health.side_effect = lambda port: self.clock.monotonic() >= 0.5
        with patch.object(runner, "_terminate_group") as terminate:
            result = runner.start_local_process(self.root, self.project, self.dep)
            terminate.assert_not_called()
        self.assertEqual(result.status, "running")
        self.assertEqual(self.health.call_count, 3)
        self.port.assert_called_once_with(self.dep.port)

    def test_docker_forwards_reads_and_skips_comments_and_writes(self):
        (self.root / "main.py").write_text(
            "import os\n"
            '# old = os.environ["OLD_TOKEN"]\n'
            'os.environ["LOCAL"], other = pair\n'
            'token = os.environ["SERVICE_TOKEN"]\n'
            'def serve(key: os.environ.__getitem__("API_TOKEN")): pass\n'
        )
        project = inspect_project(str(self.root))
        docker = self.docker()
        self.health.return_value = True
        values = {
            "OLD_TOKEN": "old",
            "LOCAL": "host",
            "SERVICE_TOKEN": "demo",
            "API_TOKEN": "annotation",
        }
        with patch.dict(os.environ, values, clear=True):
            runner.start_local_docker(self.root, project, self.dep)
        args = docker.call_args.args[0]
        self.assertEqual(args[0], "run")
        self.assertIn("SERVICE_TOKEN=demo", args)
        self.assertIn("API_TOKEN=annotation", args)
        self.assertNotIn("OLD_TOKEN=old", args)
        self.assertNotIn("LOCAL=host", args)

    def test_docker_healthy_on_final_probe_keeps_new_container(self):
        docker = self.docker()
        self.health.side_effect = lambda port: self.clock.monotonic() >= 0.5
        result = runner.start_local_docker(self.root, self.project, self.dep)
        self.assertEqual(result.status, "running")
        self.assertEqual(result.container_id, CID)
        self.assertEqual(self.health.call_count, 3)
        self.assertEqual(
            [c.args[0][0] for c in docker.call_args_list], ["build", "ps", "run"]
        )

    def test_timeout_includes_reason_and_recent_output(self):
        self.process()

        def stop(pid):
            assert self.dep.log_path is not None
            Path(self.dep.log_path).write_text("x" * 20000 + "warming up")

        with (
            patch.object(runner, "_terminate_group", side_effect=stop) as terminate,
            self.assertRaisesRegex(
                RuntimeError, "local-process.*timed out.*8421"
            ) as error,
        ):
            runner.start_local_process(self.root, self.project, self.dep)
        terminate.assert_called_once_with(1234)
        self.assertEqual(self.dep.status, "failed")
        self.assertIsNone(self.dep.process_pid)
        self.assertTrue(str(error.exception).endswith("warming up"))
        self.assertEqual(len(str(error.exception).splitlines()[1]), runner.LOG_LIMIT)

    def test_silent_retry_preserves_history_without_reusing_old_errors(self):
        self.process()
        path = runner._run_dir(self.root, self.dep) / runner.DEPLOYMENT_LOG
        path.write_text("old failure")
        with (
            patch.object(runner, "_terminate_group"),
            self.assertRaisesRegex(RuntimeError, "timed out") as error,
        ):
            runner.start_local_process(self.root, self.project, self.dep)
        self.assertNotIn("old failure", str(error.exception))
        self.assertEqual(runner.read_deployment_log(self.root, self.dep), "old failure")

    def test_dead_launcher_cannot_claim_a_healthy_port(self):
        self.process().poll.return_value = 2
        self.health.return_value = True
        with (
            patch.object(runner, "_terminate_group") as terminate,
            self.assertRaisesRegex(RuntimeError, "exited"),
        ):
            runner.start_local_process(self.root, self.project, self.dep)
        terminate.assert_called_once_with(1234)
        self.clock.sleep.assert_not_called()

    def test_container_timeout_saves_verified_logs_before_removal(self):
        docker = self.docker(
            completed(CID),
            completed("loading"),
            completed(CID),
            completed(CID),
            completed(CID),
            completed(CID),
        )
        with self.assertRaisesRegex(
            RuntimeError, "local-docker.*timed out.*8421"
        ) as error:
            runner.start_local_docker(self.root, self.project, self.dep)
        self.assertEqual(self.dep.status, "failed")
        self.assertIsNone(self.dep.container_id)
        self.assertIn("loading", str(error.exception))
        self.assertEqual(
            runner.read_deployment_log(self.root, self.dep), str(error.exception)
        )
        self.assertNotIn("build succeeded", str(error.exception))
        self.assertEqual(docker.call_args, call(["rm", "-f", "--", CID], timeout=20))

    def test_docker_cleanup_failure_preserves_id_and_blocks_restart(self):
        docker = self.docker(
            completed(CID),
            subprocess.TimeoutExpired("docker", 5),
            completed(CID),
            completed(CID),
            completed(returncode=1),
        )
        with self.assertRaisesRegex(RuntimeError, "timed out.*Cleanup failed"):
            runner.start_local_docker(self.root, self.project, self.dep)
        self.assertEqual(self.dep.container_id, CID)
        docker.reset_mock()
        with self.assertRaisesRegex(RuntimeError, "previous cleanup"):
            runner.start_local_docker(self.root, self.project, self.dep)
        docker.assert_not_called()

    def test_stop_never_removes_unverified_container(self):
        self.dep.target = "local-docker"
        self.dep.container_id = CID
        for responses in [
            [completed(CID), completed()],
            [completed(CID), completed("b" * 64)],
            [completed("b" * 64)],
            [completed(returncode=1)],
            [subprocess.TimeoutExpired("docker", 10)],
        ]:
            with (
                self.subTest(responses=responses),
                patch.object(runner, "_docker_output", side_effect=responses) as docker,
                self.assertRaises(RuntimeError),
            ):
                runner.stop_local_docker(self.dep)
            self.assertTrue(all(c.args[0][0] == "ps" for c in docker.call_args_list))
            self.assertEqual(self.dep.container_id, CID)

    def test_failed_removal_before_start_requires_stop_on_the_first_failure(self):
        self.dep.target = "local-docker"
        results = [completed(), completed(CID), completed(CID), completed(returncode=1)]
        with (
            patch.object(runner, "_docker_output", side_effect=results) as docker,
            self.assertRaises(runner.StartupError) as error,
        ):
            runner.start_local_docker(self.root, self.project, self.dep)
        self.assertEqual(error.exception.summary, DeploymentError.CLEANUP_FAILED)
        self.assertEqual(self.dep.container_id, CID)
        self.assertEqual(docker.call_args, call(["rm", "-f", "--", CID], timeout=20))

    def test_run_diagnostics_survive_invalid_utf8(self):
        real_run = subprocess.run

        def docker(args, **kwargs):
            self.assertEqual(args, ["docker", "run"])
            script = (
                "import sys\n"
                "sys.stderr.buffer.write(b'invalid mount: \\xff')\n"
                "sys.exit(125)"
            )
            return real_run([sys.executable, "-c", script], **kwargs)

        with patch.object(subprocess, "run", side_effect=docker):
            result = runner._docker_output(["run"])
        self.assertEqual(result.returncode, 125)
        self.assertIn("invalid mount:", result.stderr)

    @unittest.skipUnless(os.name == "posix", "requires POSIX file permissions")
    def test_run_log_replaces_a_symlink_without_writing_to_its_target(self):
        public = self.root / runner.DEPLOYMENT_LOG
        public.write_text("app log")
        private = self.root / "run.log"
        private.symlink_to(public)
        self.assertTrue(runner._save_run_log(self.root, completed("detail", 125)))
        self.assertEqual(public.read_text(), "app log")
        self.assertEqual(private.read_text(), "detail")
        self.assertEqual(private.stat().st_mode & 0o777, 0o600)

    def test_run_log_write_failure_still_cleans_up_the_container(self):
        self.dep.target = "local-docker"
        (runner._run_dir(self.root, self.dep) / "run.log").mkdir()
        failure = subprocess.CompletedProcess(["docker"], 125, "", "private error")
        with (
            patch.object(
                runner,
                "_docker_output",
                side_effect=[
                    completed(),
                    completed(),
                    failure,
                    completed(CID),
                    completed(CID),
                    completed(),
                ],
            ) as docker,
            self.assertRaises(runner.StartupError) as error,
        ):
            runner.start_local_docker(self.root, self.project, self.dep)
        self.assertEqual(error.exception.summary, DeploymentError.RUN_FAILED)
        self.assertNotIn(
            "private error", runner.read_deployment_log(self.root, self.dep)
        )
        self.assertEqual(docker.call_args, call(["rm", "-f", "--", CID], timeout=20))

    def test_run_timeout_recovers_by_label_and_never_exposes_command(self):
        self.dep.target = "local-docker"
        with (
            patch.object(
                runner,
                "_docker_output",
                side_effect=[
                    completed(),
                    completed(),
                    subprocess.TimeoutExpired(["docker", "sensitive"], 30),
                    completed(CID),
                    completed(CID),
                    completed(CID),
                ],
            ) as docker,
            self.assertRaisesRegex(RuntimeError, "docker run failed") as error,
        ):
            runner.start_local_docker(self.root, self.project, self.dep)
        self.assertNotIn("sensitive", str(error.exception))
        self.assertNotIn(
            "TimeoutExpired", runner.read_deployment_log(self.root, self.dep)
        )
        self.assertIn("name=^/demo$", docker.call_args_list[3].args[0])
        self.assertEqual(docker.call_args, call(["rm", "-f", "--", CID], timeout=20))

    def test_stale_status_probe_cannot_undo_a_retry(self):
        store = Store(self.root / "store.json")
        self.dep.status = "running"
        store.upsert_deployment(self.dep)
        retry = self.dep.model_copy(update={"process_pid": 5678})

        def probe(old):
            store.upsert_deployment(retry)
            old.status = "stopped"
            return old

        self.assertEqual(store.refresh_deployment(self.dep, probe), retry)
        self.assertEqual(store.get_deployment(self.dep.id), retry)

    def test_api_retains_failed_identity_until_cleanup_succeeds(self):
        store = Store(self.root / "store.json")
        store.upsert_project(self.project)
        store.upsert_deployment(self.dep)
        with (
            patch("app.store.Store", return_value=store),
            patch("app.trace_store.TraceStore"),
        ):
            api = run_module("app.main")
        client = api["app"].test_client()
        url = "/api/deployments/dep"
        self.process()
        with (
            patch.object(runner, "_run_dir", return_value=self.root),
            patch.object(runner, "_terminate_group", side_effect=RuntimeError("busy")),
        ):

            def competing_request(port):
                self.assertEqual(client.post(url + "/start").status_code, 409)
                self.assertEqual(client.post(url + "/stop").status_code, 409)
                self.assertEqual(client.delete(url).status_code, 409)
                return False

            self.health.side_effect = competing_request
            failure = client.post(url + "/start").json["deployment"]
            self.assertEqual(failure["status"], "failed")
            self.assertIn("Cleanup failed", failure["error"])
            self.assertNotIn("busy", failure["error"])
            self.assertIn(
                "previous cleanup",
                client.post(url + "/start").json["deployment"]["error"],
            )
            with self.assertLogs(api["app"].logger, "ERROR"):
                self.assertEqual(client.delete(url).status_code, 409)
            self.assertEqual(store.list_deployments()[0].process_pid, 1234)
        with patch.object(runner, "_terminate_group") as stop:
            self.assertEqual(
                client.post(url + "/stop").json["deployment"]["status"], "stopped"
            )
            stop.assert_called_once_with(1234)
        self.assertIsNone(store.list_deployments()[0].process_pid)


class ProbeTests(unittest.TestCase):
    def test_only_direct_success_is_healthy(self):
        with patch("http.client.HTTPConnection") as connection:
            client = connection.return_value
            for status in (200, 204, 302, 404, 503):
                with self.subTest(status=status):
                    client.getresponse.return_value.__enter__.return_value.status = (
                        status
                    )
                    self.assertEqual(runner._healthy(8123), 200 <= status < 300)
                    client.request.assert_called_with("GET", "/health")
            for error in (ConnectionResetError, TimeoutError):
                client.getresponse.side_effect = error
                self.assertFalse(runner._healthy(8123))
            self.assertEqual(client.close.call_count, 7)

    @unittest.skipUnless(os.name == "posix", "requires POSIX process groups")
    def test_kill_worker_after_launcher_exits(self):
        # Use two direct children in one group so the test can reap both
        # even in containers whose PID 1 does not reap orphaned workers.
        launcher = self.enterContext(
            subprocess.Popen(
                [sys.executable, "-c", "import time; time.sleep(30)"], process_group=0
            )
        )
        self.addCleanup(launcher.kill)
        command = """import signal, time
signal.signal(signal.SIGTERM, signal.SIG_IGN)
print('ready', flush=True)
time.sleep(30)
"""
        worker = self.enterContext(
            subprocess.Popen(
                [sys.executable, "-c", command],
                process_group=launcher.pid,
                stdout=subprocess.PIPE,
                text=True,
            )
        )
        self.addCleanup(worker.kill)
        assert worker.stdout is not None
        self.assertEqual(worker.stdout.readline(), "ready\n")
        launcher.terminate()
        launcher.wait(timeout=3)
        original = runner._group_exists

        def group_exists(pid):
            worker.poll()
            return original(pid)

        with (
            patch.object(runner, "_group_exists", group_exists),
            patch.object(runner, "STOP_GRACE", 0.3),
        ):
            runner._terminate_group(launcher.pid)
        self.assertEqual(worker.returncode, -signal.SIGKILL)
