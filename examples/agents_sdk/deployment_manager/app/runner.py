from __future__ import annotations

import http.client
import os
import re
import shutil
import signal
import socket
import subprocess
import tempfile
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Never

from .dockerfile_writer import ensure_dockerfile
from .models import DEPLOYMENT_ID, Deployment, DeploymentError, Project, now_iso

RESERVED_CONTAINER_ENV = {
    "HOST",
    "PORT",
    "SANDBOX_BACKEND",
    "AGENTS_SDK_MANAGER",
    "AGENTS_SDK_PROJECT",
    "AGENTS_SDK_PROJECT_ID",
    "AGENTS_SDK_DEPLOYMENT_ID",
    "AGENTS_SDK_DEPLOYMENT_DATA_DIR",
    "AGENTS_SDK_MANAGER_TRACE_ENDPOINT",
    "PYTHONPATH",
}
TRACE_CAPTURE_RUNTIME = (
    Path(__file__).resolve().parents[1] / "runtime" / "trace_capture"
)

STARTUP_TIMEOUT = 30
POLL_INTERVAL = 0.25
STOP_GRACE = 1.0
LOG_LIMIT = 12_000
# Earlier runners could write manager diagnostics to orchestrator.log before
# saving a failure. Keep those files local even when the record looks healthy.
DEPLOYMENT_LOG = "deployment.log"
# Keep the launcher until poll() can reap it, including on a later Stop request.
_processes: dict[int, subprocess.Popen] = {}


class StartupError(RuntimeError):
    """Keep diagnostics separate from the summary returned by the API."""

    def __init__(self, summary: DeploymentError, details: str = "") -> None:
        super().__init__(details or summary)
        self.summary = summary


def _group_exists(pid: int) -> bool:
    if pid <= 1:
        return False
    process = _processes.get(pid)
    if process is not None and process.poll() is not None:
        _processes.pop(pid, None)
    try:
        os.killpg(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def _terminate_group(pid: int) -> None:
    # The launcher may exit before a worker that ignored SIGTERM.
    for sig in (signal.SIGTERM, signal.SIGKILL):
        if not _group_exists(pid):
            return
        try:
            os.killpg(pid, sig)
        except ProcessLookupError:
            break
        except OSError as exc:
            raise RuntimeError(f"could not signal process group {pid}") from exc
        deadline = time.monotonic() + STOP_GRACE
        while _group_exists(pid):
            if time.monotonic() >= deadline:
                break
            time.sleep(0.05)
        else:
            return
    if _group_exists(pid):
        raise RuntimeError(f"process group {pid} is still present")


def _healthy(port: int) -> bool:
    # A Docker port publisher can complete a TCP handshake with no backend.
    # Connect directly to loopback and never follow a redirect.
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=0.5)
    try:
        conn.request("GET", "/health")
        with conn.getresponse() as response:
            return 200 <= response.status < 300
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def _wait_for_health(
    deployment: Deployment, alive: Callable[[], bool], *, log_start: int = 0
) -> Deployment:
    deadline = time.monotonic() + STARTUP_TIMEOUT
    deployment.status = "starting"
    while True:
        # A service may become ready during the last sleep.
        final_probe = time.monotonic() >= deadline
        ready = _healthy(deployment.port)
        if not alive():
            summary = DeploymentError.EXITED
            reason = "exited before readiness"
            break
        if ready:
            deployment.status = "running"
            return deployment
        if final_probe:
            summary = DeploymentError.TIMED_OUT
            reason = f"startup timed out after {STARTUP_TIMEOUT}s"
            break
        time.sleep(min(POLL_INTERVAL, max(0, deadline - time.monotonic())))

    _fail_startup(
        deployment,
        f"{deployment.target} {reason} (/health on port {deployment.port})",
        summary=summary,
        log_start=log_start,
    )


def _fail_startup(
    deployment: Deployment,
    message: str,
    *,
    summary: DeploymentError = DeploymentError.RUN_FAILED,
    log_start: int = 0,
) -> Never:
    docker = deployment.target == "local-docker"
    # Capture verified container output before removal, even on early exit.
    logs = read_container_log(deployment, tail=100) if docker else None
    try:
        if docker:
            stop_local_docker(deployment)
        else:
            stop_local_process(deployment)
    except RuntimeError:
        summary = DeploymentError.CLEANUP_FAILED
        message += f". {summary}"
    deployment.status = "failed"
    if not docker:
        logs = read_log(deployment.log_path, limit=LOG_LIMIT, start=log_start)
    if logs:
        message += "\n" + logs[-LOG_LIMIT:]
    if docker and deployment.log_path:
        try:
            Path(deployment.log_path).write_text(message, encoding="utf-8")
        except OSError:
            pass  # The API also stores the failure in deployment.error.
    raise StartupError(summary, message)


def _port_is_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.25):
            return True
    except OSError:
        return False


def _run_dir(state_root: Path, deployment: Deployment) -> Path:
    run_dir = state_root / "deployments" / deployment.id
    run_dir.mkdir(parents=True, exist_ok=True)
    return run_dir


def _data_dir(state_root: Path, deployment: Deployment) -> Path:
    data_dir = _run_dir(state_root, deployment) / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    return data_dir


def _seed_data_dir(project: Project, data_dir: Path) -> None:
    source = Path(project.path) / "data"
    if not source.is_dir() or any(data_dir.iterdir()):
        return
    for item in source.iterdir():
        target = data_dir / item.name
        if item.is_dir():
            shutil.copytree(item, target)
        else:
            shutil.copy2(item, target)


def _pythonpath_with_trace_capture(existing: str | None, runtime_path: str) -> str:
    if existing:
        return f"{runtime_path}{os.pathsep}{existing}"
    return runtime_path


def _manager_trace_endpoint(target: str) -> str:
    port = os.environ.get("PORT", "8732")
    host = "host.docker.internal" if target == "local-docker" else "127.0.0.1"
    return f"http://{host}:{port}/api/traces/ingest"


def _slug(value: str) -> str:
    slug = "".join(char.lower() if char.isalnum() else "-" for char in value).strip("-")
    return "-".join(part for part in slug.split("-") if part)


def _container_name(project: Project, deployment: Deployment) -> str:
    display_name = (
        project.name if deployment.name == f"{project.name} local" else deployment.name
    )
    return _slug(display_name)


def _image_tag(project: Project, deployment: Deployment) -> str:
    safe_name = "".join(
        char if char.isalnum() else "-" for char in project.name.lower()
    ).strip("-")
    return deployment.image_tag or f"agents-sdk/{safe_name}:{deployment.id}"


def _docker_output(
    args: list[str], *, timeout: int = 10
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        # A malformed byte in a run diagnostic should not discard the whole message.
        errors="replace" if args[0] == "run" else "strict",
        check=False,
        timeout=timeout,
    )


def _container_is_running(container_id: str | None) -> bool:
    if not container_id:
        return False
    try:
        completed = _docker_output(
            ["inspect", "-f", "{{.State.Running}}", container_id]
        )
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError):
        return False
    return completed.returncode == 0 and completed.stdout.strip() == "true"


def _remove_managed_container(
    deployment: Deployment, *, stale_name: str | None = None
) -> None:
    # Resolve a stale name once. Only remove a full ID with both expected labels.
    cid = deployment.container_id
    name = stale_name or deployment.container_name
    if not cid and not name:
        return
    selector = f"id={cid}" if cid else f"name=^/{re.escape(name or '')}$"
    try:
        found = _docker_output(
            ["ps", "--all", "--quiet", "--no-trunc", "--filter", selector]
        )
        if found.returncode:
            raise RuntimeError("could not check container ownership")
        full_id = found.stdout.strip()
        if not full_id:
            return
        if (
            not re.fullmatch(r"[0-9a-f]{64}", full_id)
            or (cid and full_id != cid)
            or not _owns_container(full_id, deployment.id)
        ):
            raise RuntimeError("refusing to remove an unverified container")
        deployment.container_id = full_id
        removed = _docker_output(["rm", "-f", "--", full_id], timeout=20)
        if removed.returncode:
            raise RuntimeError(f"could not remove container {full_id[:12]}")
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError) as exc:
        raise RuntimeError("could not confirm Docker cleanup") from exc


def refresh_status(deployment: Deployment) -> Deployment:
    if deployment.status != "running":
        return deployment
    if deployment.target == "local-docker":
        running = _container_is_running(
            deployment.container_id or deployment.container_name
        )
    else:
        running = deployment.process_pid and _group_exists(deployment.process_pid)
        if not running:
            deployment.process_pid = None
    if not running:
        deployment.status = "stopped"
        deployment.stopped_at = deployment.stopped_at or now_iso()
    return deployment


def _already_running(deployment: Deployment) -> bool:
    refresh_status(deployment)
    if deployment.status == "running":
        if _healthy(deployment.port):
            return True
        raise StartupError(DeploymentError.UNHEALTHY)
    if deployment.status == "stopped":
        # Earlier versions retained the PID after Stop. It may have been reused.
        deployment.process_pid = None
    if deployment.status == "failed" and (
        deployment.process_pid or deployment.container_id or deployment.container_name
    ):
        raise StartupError(DeploymentError.CLEANUP_INCOMPLETE)
    if not 1 <= deployment.port <= 65535:
        raise RuntimeError("deployment port must be between 1 and 65535")
    if _port_is_open(deployment.port):
        raise StartupError(
            DeploymentError.PORT_IN_USE, f"port {deployment.port} is already in use"
        )
    return False


def start_local_process(
    state_root: Path,
    project: Project,
    deployment: Deployment,
) -> Deployment:
    if _already_running(deployment):
        return deployment
    if not project.run_command:
        raise StartupError(DeploymentError.NO_COMMAND)

    run_dir = _run_dir(state_root, deployment)
    data_dir = _data_dir(state_root, deployment)
    _seed_data_dir(project, data_dir)
    log_path = run_dir / DEPLOYMENT_LOG
    env = os.environ.copy()
    env.update(
        {
            "HOST": "127.0.0.1",
            "PORT": str(deployment.port),
            "SANDBOX_BACKEND": deployment.sandbox_backend,
            "AGENTS_SDK_MANAGER": "true",
            "AGENTS_SDK_PROJECT": project.name,
            "AGENTS_SDK_PROJECT_ID": project.id,
            "AGENTS_SDK_DEPLOYMENT_ID": deployment.id,
            "AGENTS_SDK_DEPLOYMENT_DATA_DIR": str(data_dir),
            "AGENTS_SDK_MANAGER_TRACE_ENDPOINT": _manager_trace_endpoint(
                "local-process"
            ),
            "PYTHONPATH": _pythonpath_with_trace_capture(
                env.get("PYTHONPATH"), str(TRACE_CAPTURE_RUNTIME)
            ),
        }
    )
    started_at = datetime.now(UTC).isoformat()
    with log_path.open("ab") as handle:
        log_start = handle.tell()
        process = subprocess.Popen(
            project.run_command,
            cwd=project.path,
            env=env,
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
    _processes[process.pid] = process
    deployment.process_pid = process.pid
    deployment.log_path = str(log_path)
    deployment.data_path = str(data_dir)
    deployment.app_url = f"http://127.0.0.1:{deployment.port}"
    deployment.started_at = started_at
    deployment.stopped_at = None
    deployment.error = None

    return _wait_for_health(
        deployment, lambda: process.poll() is None, log_start=log_start
    )


def _save_run_log(run_dir: Path, run: subprocess.CompletedProcess[str]) -> bool:
    # Only save captured output. The command arguments can contain credentials.
    output = (run.stdout or "") + (run.stderr or "")
    if not output:
        return False
    try:
        # Replace any old file or symlink without writing through it.
        with tempfile.TemporaryDirectory(dir=run_dir) as staging:
            log = Path(staging) / "run.log"
            log.write_text(output, encoding="utf-8")
            log.chmod(0o600)
            log.replace(run_dir / "run.log")
    except OSError:
        return False  # A diagnostic write must never skip container cleanup.
    return True


def start_local_docker(
    state_root: Path,
    project: Project,
    deployment: Deployment,
) -> Deployment:
    if _already_running(deployment):
        return deployment

    run_dir = _run_dir(state_root, deployment)
    data_dir = _data_dir(state_root, deployment)
    _seed_data_dir(project, data_dir)
    uploads_dir = data_dir / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)
    log_path = run_dir / DEPLOYMENT_LOG
    dockerfile_path = ensure_dockerfile(project)
    image_tag = _image_tag(project, deployment)
    container_name = _container_name(project, deployment)

    build = _docker_output(
        ["build", "-t", image_tag, "-f", str(dockerfile_path), str(project.path)],
        timeout=180,
    )
    build_output = (build.stdout or "") + (build.stderr or "")
    if build.returncode != 0:
        # Concurrent log requests may still have the previous run's log path.
        (run_dir / "build.log").write_text(build_output, encoding="utf-8")
        deployment.log_path = None
        raise StartupError(DeploymentError.BUILD_FAILED)
    log_path.write_text(build_output, encoding="utf-8")

    try:
        _remove_managed_container(deployment, stale_name=container_name)
    except RuntimeError as exc:
        if deployment.container_id or deployment.container_name:
            raise StartupError(DeploymentError.CLEANUP_FAILED) from exc
        raise StartupError(DeploymentError.CONTAINER_CONFLICT) from exc
    deployment.container_id = None

    env_args = [
        "-e",
        "HOST=0.0.0.0",
        "-e",
        f"PORT={deployment.port}",
        "-e",
        f"SANDBOX_BACKEND={deployment.sandbox_backend}",
        "-e",
        "AGENTS_SDK_MANAGER=true",
        "-e",
        f"AGENTS_SDK_PROJECT={project.name}",
        "-e",
        f"AGENTS_SDK_PROJECT_ID={project.id}",
        "-e",
        f"AGENTS_SDK_DEPLOYMENT_ID={deployment.id}",
        "-e",
        "AGENTS_SDK_DEPLOYMENT_DATA_DIR=/app/.agents-deployment-data",
        "-e",
        f"AGENTS_SDK_MANAGER_TRACE_ENDPOINT={_manager_trace_endpoint('local-docker')}",
        "-e",
        "PYTHONPATH=/app/.agents-manager-pythonpath",
    ]
    for name in sorted(
        set(
            project.required_env
            + project.optional_env
            + ["OPENAI_API_KEY", "SANDBOX_IMAGE"]
        )
    ):
        if name in RESERVED_CONTAINER_ENV:
            continue
        value = os.environ.get(name)
        if value:
            env_args.extend(["-e", f"{name}={value}"])

    volume_args = [
        "-v",
        f"{TRACE_CAPTURE_RUNTIME}:/app/.agents-manager-pythonpath:ro",
        "-v",
        f"{data_dir}:/app/.agents-deployment-data",
        "-v",
        f"{data_dir}:/app/data",
        "-v",
        f"{uploads_dir}:/app/uploads",
    ]
    if deployment.requires_docker_socket:
        volume_args.extend(["-v", "/var/run/docker.sock:/var/run/docker.sock"])

    started_at = datetime.now(UTC).isoformat()
    args = [
        "run",
        "-d",
        "--name",
        container_name,
        "--label",
        "agents-sdk.manager=true",
        "--label",
        f"agents-sdk.project={project.name}",
        "--label",
        f"agents-sdk.deployment-id={deployment.id}",
        "--label",
        "agents-sdk.role=orchestrator",
        "-p",
        f"127.0.0.1:{deployment.port}:{deployment.port}",
        *env_args,
        *volume_args,
        image_tag,
    ]
    deployment.container_name = container_name
    deployment.log_path = str(log_path)
    try:
        run = _docker_output(args, timeout=30)
    except subprocess.TimeoutExpired:
        # The daemon may have created the container before the CLI timed out.
        # Do not include command arguments (which can contain credentials).
        _fail_startup(deployment, "docker run failed. Docker did not respond in time.")
    except (OSError, UnicodeDecodeError):
        _fail_startup(deployment, "docker run failed. Check the Docker CLI.")
    if run.returncode or not re.fullmatch(r"[0-9a-f]{64}", run.stdout.strip()):
        summary = (
            DeploymentError.RUN_FAILED_WITH_LOG
            if _save_run_log(run_dir, run)
            else DeploymentError.RUN_FAILED
        )
        _fail_startup(
            deployment,
            "docker run failed. Check the container name, port mapping and Docker daemon.",
            summary=summary,
        )

    deployment.container_id = run.stdout.strip()
    deployment.image_tag = image_tag
    deployment.dockerfile_path = str(dockerfile_path)
    deployment.process_pid = None
    deployment.data_path = str(data_dir)
    deployment.app_url = f"http://127.0.0.1:{deployment.port}"
    deployment.started_at = started_at
    deployment.stopped_at = None
    deployment.error = None

    return _wait_for_health(
        deployment, lambda: _container_is_running(deployment.container_id)
    )


def stop_local_process(deployment: Deployment) -> Deployment:
    if deployment.process_pid and deployment.status != "stopped":
        _terminate_group(deployment.process_pid)
    deployment.process_pid = None
    deployment.status = "stopped"
    deployment.stopped_at = now_iso()
    return deployment


def stop_local_docker(deployment: Deployment) -> Deployment:
    _remove_managed_container(deployment)
    deployment.container_id = None
    deployment.container_name = None
    deployment.status = "stopped"
    deployment.stopped_at = now_iso()
    return deployment


def read_log(path: str | None, *, limit: int = 60000, start: int = 0) -> str:
    if not path:
        return ""
    try:
        with Path(path).open("rb") as handle:
            size = handle.seek(0, os.SEEK_END)
            handle.seek(max(start, size - limit))
            return handle.read(limit).decode("utf-8", errors="replace")
    except OSError:
        return ""


def _owns_container(container_id: str, deployment_id: str) -> bool:
    result = _docker_output(
        [
            "ps",
            "--all",
            "--quiet",
            "--no-trunc",
            "--filter",
            f"id={container_id}",
            "--filter",
            "label=agents-sdk.manager=true",
            "--filter",
            f"label=agents-sdk.deployment-id={deployment_id}",
        ],
        timeout=5,
    )
    return result.returncode == 0 and result.stdout.strip() == container_id


def read_container_log(deployment: Deployment, *, tail: int = 200) -> str | None:
    """Return verified Docker output, including empty logs, or None if unavailable."""
    container_id = deployment.container_id
    if (
        deployment.target != "local-docker"
        or not container_id
        or not re.fullmatch(r"[0-9a-f]{64}", container_id)
    ):
        return None
    try:
        if not _owns_container(container_id, deployment.id):
            return None
        completed = _docker_output(
            ["logs", "--tail", str(tail), "--", container_id], timeout=5
        )
        # Docker can resolve a removed ID as another container's name. Discard
        # the output if the original container disappeared during the read.
        if completed.returncode or not _owns_container(container_id, deployment.id):
            return None
    except (OSError, subprocess.TimeoutExpired, UnicodeDecodeError):
        return None
    return completed.stdout + completed.stderr


def read_deployment_log(
    state_root: Path, deployment: Deployment, *, limit: int = 60000
) -> str:
    output = read_container_log(deployment, tail=max(1, limit // 120))
    if output:
        return output[-limit:]

    # Only serve the log the runner creates for this deployment. A saved
    # path or a symlink must not redirect the fallback to manager files.
    if not deployment.log_path or not DEPLOYMENT_ID.fullmatch(deployment.id):
        return ""
    relative = Path("deployments") / deployment.id / DEPLOYMENT_LOG
    path = state_root / relative
    if Path(deployment.log_path) != path:
        return ""
    try:
        resolved = path.resolve(strict=True)
        if resolved != state_root.resolve() / relative:
            return ""
    except (OSError, RuntimeError, ValueError):
        return ""
    return read_log(str(resolved), limit=limit)
