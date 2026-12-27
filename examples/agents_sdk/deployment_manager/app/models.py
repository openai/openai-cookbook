from __future__ import annotations

import re
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import (
    BaseModel,
    Field,
    ValidationInfo,
    ValidatorFunctionWrapHandler,
    WrapValidator,
    model_validator,
)

DEFAULT_APP_PORT = 8421
DEPLOYMENT_ID = re.compile(r"[\w-]+")
TCP_PORT_MIN = 1
TCP_PORT_MAX = 65535
_STORED_RECORD = object()


def _validate_port(
    value: object, handler: ValidatorFunctionWrapHandler, info: ValidationInfo
) -> int:
    if isinstance(value, bool):
        raise ValueError("A port cannot be a boolean")
    # Older managers wrote out-of-range integers. Keep them visible for cleanup.
    if info.context is _STORED_RECORD and isinstance(value, int):
        return value
    return handler(value)


TCPPort = Annotated[
    int, Field(ge=TCP_PORT_MIN, le=TCP_PORT_MAX), WrapValidator(_validate_port)
]


def now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


class ImportProjectRequest(BaseModel):
    path: str


class CreateDeploymentRequest(BaseModel):
    project_id: str
    name: str | None = None
    target: Literal["local-process", "local-docker"] = "local-docker"
    port: TCPPort | None = None
    sandbox_backend: str = "docker"


class _PortRecord(BaseModel):
    port: TCPPort = DEFAULT_APP_PORT

    @classmethod
    def from_store(cls, record: object) -> Self:
        return cls.model_validate(record, context=_STORED_RECORD)

    @property
    def has_valid_port(self) -> bool:
        return TCP_PORT_MIN <= self.port <= TCP_PORT_MAX


class Project(_PortRecord):
    id: str
    name: str
    path: str
    pyproject_path: str | None = None
    orchestrator_entrypoint: str | None = None
    executor_entrypoint: str | None = None
    run_command: list[str] = Field(default_factory=list)
    app_url: str | None = None
    package_manager: str = "uv"
    dependencies: list[str] = Field(default_factory=list)
    required_env: list[str] = Field(default_factory=list)
    optional_env: list[str] = Field(default_factory=list)
    uses_sandbox_agent: bool = False
    uses_docker_sandbox: bool = False
    framework: str | None = None
    created_at: str = Field(default_factory=now_iso)
    metadata: dict[str, Any] = Field(default_factory=dict)


class DeploymentError(StrEnum):
    CHANGE_FAILED = "Could not update the deployment. Check the manager logs."
    START_FAILED = "Could not start the deployment. Check the manager logs."
    CLEANUP_FAILED = "Cleanup failed. Stop the deployment before retrying."
    CLEANUP_INCOMPLETE = (
        "The previous cleanup is incomplete. Stop the deployment before retrying."
    )
    UNHEALTHY = "The deployment is unhealthy. Stop it before restarting."
    PORT_IN_USE = "The deployment port is already in use."
    NO_COMMAND = "The project does not have a runnable command."
    BUILD_FAILED = "Docker build failed. Check the deployment's build.log under state/deployments/."
    CONTAINER_CONFLICT = (
        "Could not prepare the container. Check Docker and whether another "
        "container already uses this name."
    )
    RUN_FAILED = "Docker run failed. Check the deployment logs."
    EXITED = "The deployment exited before readiness. Check the deployment logs."
    TIMED_OUT = "Deployment startup timed out. Check the deployment logs."


class Deployment(_PortRecord):
    id: str
    project_id: str
    name: str
    target: Literal["local-process", "local-docker"]
    status: Literal["draft", "starting", "running", "stopped", "failed"] = "draft"
    sandbox_backend: str = "docker"
    requires_docker_socket: bool = False
    process_pid: int | None = None
    container_id: str | None = None
    container_name: str | None = None
    image_tag: str | None = None
    log_path: str | None = None
    dockerfile_path: str | None = None
    data_path: str | None = None
    app_url: str | None = None
    error: DeploymentError | None = None
    created_at: str = Field(default_factory=now_iso)
    started_at: str | None = None
    stopped_at: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _read_legacy_error(cls, record: object, info: ValidationInfo) -> object:
        if info.context is not _STORED_RECORD or not isinstance(record, dict):
            return record
        error = record.get("error")
        if not isinstance(error, str) or error in DeploymentError:
            return record
        # Older Docker runners copied the same diagnostics into the log file.
        record = {**record, "error": DeploymentError.CHANGE_FAILED}
        if record.get("target") == "local-docker":
            record["log_path"] = None
        return record


class TimelineEvent(BaseModel):
    id: str
    timestamp: str
    source: str
    type: str
    message: str
    level: str = "info"
    metadata: dict[str, Any] = Field(default_factory=dict)


class ContainerInfo(BaseModel):
    id: str
    name: str
    image: str
    status: str
    created_at: str | None = None
    role: str = "observed"
    labels: dict[str, str] = Field(default_factory=dict)


class SessionInfo(BaseModel):
    id: str
    deployment_id: str
    project_id: str
    deployment_name: str | None = None
    project_name: str | None = None
    expense_id: str
    status: str
    event_count: int
    error_count: int = 0
    trace_id: str | None = None
    trace_url: str | None = None
    started_at: str | None = None
    updated_at: str | None = None
