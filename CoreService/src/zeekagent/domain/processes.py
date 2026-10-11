"""Durable process resources and noninteractive command arguments."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from zeekagent.domain.container_network import NetworkTarget, validate_targets
from zeekagent.domain.events import SnapshotPage
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.operations import ExecutionContext

ProcessStatus = Literal["starting", "running", "stopping", "exited", "failed", "recovery_required"]
TerminationReason = Literal["completed", "cancelled", "timeout", "budget", "error", "unknown"]


class Process(StrictModel):
    id: str
    version: PositiveInt = 1
    created_at: datetime
    updated_at: datetime
    run_id: str | None
    job_id: str | None
    invocation_id: str | None = None
    operation_id: str
    generation: PositiveInt | None
    execution_context: ExecutionContext
    command_digest: str
    status: ProcessStatus = "starting"
    started_at: datetime | None = None
    finished_at: datetime | None = None
    exit_code: int | None = None
    termination_reason: TerminationReason | None = None
    stdout_artifact_id: str | None = None
    stderr_artifact_id: str | None = None
    output_cursor: str | None = None


class ProcessPage(SnapshotPage):
    pass


class ProcessStop(StrictModel):
    expected_version: PositiveInt
    expected_generation: PositiveInt | None
    reason: str = ""


class ShellInput(StrictModel):
    command: Annotated[str, Field(min_length=1, max_length=32768)]
    cwd: Annotated[str, Field(min_length=1, max_length=4096)] = "."
    shell: Literal["default", "powershell", "cmd", "bash", "sh"] = "default"
    timeout_seconds: PositiveInt | None = None
    background: bool = False


class ProcessSettings(StrictModel):
    max_output_bytes: PositiveInt = 4 * 1024 * 1024
    max_processes: PositiveInt = 10


class NetworkShellInput(ShellInput):
    network_targets: Annotated[list[NetworkTarget], Field(max_length=64)] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    _network_targets = field_validator("network_targets")(validate_targets)


class ScopedShellInput(NetworkShellInput):
    sandbox_permissions: Literal["use_default", "require_escalated"] = "use_default"
    justification: Annotated[str, Field(min_length=1, max_length=2000)] | None = None

    @model_validator(mode="after")
    def explain_escalation(self) -> Self:
        if self.sandbox_permissions == "require_escalated" and not self.justification:
            raise ValueError("Explain the required outside-workspace access in justification.")
        return self


class GetProcessInput(StrictModel):
    process_id: Annotated[str, Field(min_length=1)]
    wait_seconds: Annotated[int, Field(strict=True, ge=0, le=30)] = 0


class StopProcessInput(StrictModel):
    process_id: Annotated[str, Field(min_length=1)]
