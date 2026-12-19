"""Durable process resources and noninteractive command arguments."""

from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from zeekagent.domain.container_network import NetworkTarget, validate_targets
from zeekagent.domain.events import SnapshotPage
from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.domain.hyper_joint import HyperBrowserObservation
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.serialization import content_digest

ProcessStatus = Literal["starting", "running", "stopping", "exited", "failed", "recovery_required"]
TerminationReason = Literal["completed", "cancelled", "timeout", "budget", "error", "unknown"]


class Process(StrictModel):
    joint_browser: HyperBrowserObservation | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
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


def validation_launch_ref(
    process: Process, stderr_digest: str, method: str, entry: str, count: int
) -> str:
    """Address a host observation without retaining PIDs, paths or command arguments."""
    return content_digest(
        [
            "unittest-child/1",
            process.run_id,
            process.generation,
            process.invocation_id,
            process.id,
            process.operation_id,
            process.command_digest,
            stderr_digest,
            method,
            entry,
            count,
        ]
    )


class ProcessStop(StrictModel):
    expected_version: PositiveInt
    expected_generation: PositiveInt | None
    reason: str = ""


class CommandInput(StrictModel):
    input_paths: Annotated[list[str], Field(max_length=256)] = Field(
        default_factory=list,
        exclude_if=lambda value: not value,
        description="Required workspace-relative files or directories in the command snapshot. "
        "Use '.' for integrated checks. This declares dependencies, never extra permissions.",
    )

    @field_validator("input_paths")
    @classmethod
    def exact_input_paths(cls, paths: list[str]) -> list[str]:
        for path in paths:
            if path != ".":
                validate_snapshot_path(path)
            if any(character in path for character in "*?[]"):
                raise ValueError("Required inputs must be exact files or directories.")
        return list(dict.fromkeys(paths))

    command: Annotated[str, Field(min_length=1, max_length=32768)] | None = None
    program: Annotated[str, Field(min_length=1, max_length=4096)] | None = None
    argv: Annotated[list[str], Field(max_length=256)] = Field(default_factory=list)
    cwd: Annotated[str, Field(min_length=1, max_length=4096)] = "."
    shell: Literal["default", "powershell", "cmd", "bash", "sh"] = "default"
    timeout_seconds: PositiveInt | None = None

    @model_validator(mode="after")
    def one_command_form(self) -> Self:
        if self.command is None and self.program is None:
            raise ValueError(
                "Missing execution target: provide program for direct execution or command "
                "for a shell command. argv cannot execute by itself; it contains arguments "
                'only. For example, use program="node", argv=["--version"].'
            )
        if self.command is not None and self.program is not None:
            raise ValueError(
                "Provide either command or program, never both. For direct execution use "
                'program="node", argv=["--version"]; argv contains arguments only, not the '
                'program name. For a shell command use command="node --version" without argv.'
            )
        if self.command is not None and self.argv:
            raise ValueError("argv requires a direct program.")
        if self.program is not None and self.shell != "default":
            raise ValueError("A direct program does not select a shell.")
        values = [self.command or self.program or "", *self.argv]
        if any("\x00" in value for value in values) or sum(map(len, values)) > 32768:
            raise ValueError("The command must be NUL-free and within the argument limit.")
        return self


class ShellInput(CommandInput):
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
    write_paths: Annotated[list[str], Field(max_length=256)] | None = None

    @field_validator("write_paths")
    @classmethod
    def exact_write_paths(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        for path in value:
            validate_snapshot_path(path)
            if any(character in path for character in "*?[]"):
                raise ValueError("Publishable files must use exact relative paths.")
        if len(set(path.casefold() for path in value)) != len(value):
            raise ValueError("Publishable files must be distinct.")
        return value

    @model_validator(mode="after")
    def explain_escalation(self) -> Self:
        if self.sandbox_permissions == "require_escalated" and not self.justification:
            raise ValueError("Explain the required outside-workspace access in justification.")
        if self.write_paths is not None and (
            self.background or self.sandbox_permissions != "use_default" or self.network_targets
        ):
            raise ValueError("Snapshot commands are foreground, isolated and offline.")
        return self


class GetProcessInput(StrictModel):
    process_id: Annotated[str, Field(min_length=1)]
    wait_seconds: Annotated[int, Field(strict=True, ge=0, le=30)] = 0


class StopProcessInput(StrictModel):
    process_id: Annotated[str, Field(min_length=1)]
