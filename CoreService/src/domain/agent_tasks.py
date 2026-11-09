"""Persistent task contracts separate an assignment's identity from execution attempts."""

from typing import Annotated, Any, Literal, Self

from pydantic import Field, field_validator, model_validator

from zeekagent.domain.artifacts import MAX_TASK_ARTIFACT_INPUTS
from zeekagent.domain.models import StrictModel
from zeekagent.domain.module_pipeline import PlanId
from zeekagent.domain.resources import InputImageBlock
from zeekagent.domain.task_constraints import ScopeTarget
from zeekagent.domain.verification_policy import VerificationStrategy

TaskStatus = Literal[
    "queued",
    "running",
    "blocked",
    "succeeded",
    "accepted",
    "failed",
    "cancelling",
    "cancelled",
    "unknown",
]


TaskPurpose = Literal["analysis", "implementation", "verification"]
TaskCapability = Literal[
    "file_read", "file_edit", "validation", "web_read", "artifact_read", "skill_read"
]


class AgentTaskContract(StrictModel):
    title: Annotated[str, Field(min_length=1, max_length=160)]
    purpose: TaskPurpose
    role_brief: str = Field(
        default="",
        max_length=4096,
        exclude_if=lambda value: not value,
        description="Task guidance only. It cannot grant authority or change policy.",
    )
    read_paths: list[ScopeTarget] | None = Field(
        default=None,
        max_length=256,
        exclude_if=lambda value: value is None,
        description="Restrict the fixed input view with file/subtree selectors. Include every "
        "writable file, including new files; [] grants no file reads and cannot accompany writes. "
        "Omit to inherit the admitted view.",
    )
    template_ref: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    requested_capabilities: list[TaskCapability] | None = Field(default=None, max_length=6)
    task: Annotated[str, Field(min_length=1, max_length=32768)]
    context: Annotated[str, Field(max_length=32768)] = ""
    acceptance_criteria: Annotated[list[str], Field(min_length=1, max_length=64)]
    non_goals: Annotated[list[str], Field(max_length=64)] = Field(default_factory=list)
    writable_paths: Annotated[list[str], Field(max_length=256)] = Field(default_factory=list)
    owner_key: PlanId | None = None
    depends_on: Annotated[list[str], Field(max_length=64)] = Field(default_factory=list)
    input_artifact_ids: list[str] = Field(
        default_factory=list,
        max_length=MAX_TASK_ARTIFACT_INPUTS,
        exclude_if=lambda value: not value,
        description="Explicit immutable artifact inputs admitted from the parent's scope. "
        "An ID in prose does not grant access. Own outputs and accepted declared dependency "
        "outputs remain readable without copying their contents into the task prompt.",
    )
    images: Annotated[list[InputImageBlock], Field(max_length=16)] = Field(
        default_factory=list,
        description="Original images supplied directly to the task model. User images must "
        "belong to this conversation's current context; generated screenshots must also be "
        "explicitly granted in input_artifact_ids. Neither field bypasses parent authority.",
    )

    @property
    def result_format(self) -> Literal["summary", "delivery", "verification"]:
        if self.purpose == "verification":
            return "verification"
        return "delivery" if self.purpose == "implementation" else "summary"

    @model_validator(mode="after")
    def purpose_bounds_effects(self) -> Self:
        if self.purpose != "implementation" and self.writable_paths:
            raise ValueError("Analysis and verification tasks are read-only.")
        if self.purpose == "implementation" and not self.writable_paths:
            raise ValueError("Implementation tasks require exact writable files.")
        if self.read_paths is not None:
            if len({(item.kind, item.path) for item in self.read_paths}) != len(self.read_paths):
                raise ValueError("Read scope targets must be unique.")
            missing = [
                path
                for path in self.writable_paths
                if not any(item.matches(path) for item in self.read_paths)
            ]
            if missing:
                raise ValueError(
                    "Writable files must be included in the explicit read scope. Missing: "
                    + ", ".join(missing)
                    + ". Include these exact new files in read_paths; [] grants no file reads."
                )
        if self.requested_capabilities is not None:
            if len(set(self.requested_capabilities)) != len(self.requested_capabilities):
                raise ValueError("Requested capabilities must be unique.")
            if self.purpose != "implementation" and "file_edit" in self.requested_capabilities:
                raise ValueError("Analysis and verification tasks are read-only.")
        return self

    @field_validator("writable_paths")
    @classmethod
    def exact_files(cls, paths: list[str]) -> list[str]:
        if len(set(paths)) != len(paths):
            raise ValueError("Write paths must be unique.")
        for path in paths:
            if (
                len(path) > 4096
                or any(char in path for char in "\\:\x00*?[]")
                or any(part in {"", ".", ".."} for part in path.split("/"))
            ):
                raise ValueError(
                    "Declare exact relative files; directory-wide writes are forbidden."
                )
        return paths

    @field_validator("acceptance_criteria", "non_goals")
    @classmethod
    def bounded_text(cls, values: list[str]) -> list[str]:
        if any(not value.strip() or len(value) > 4096 for value in values):
            raise ValueError("Contract entries must contain between one and 4096 characters.")
        return values


class AgentTask(StrictModel):
    id: str
    development_id: str
    run_id: str
    generation: int
    logical_key: str
    managed_by: Literal["coordinator", "verification"] = Field(
        default="coordinator", exclude_if=lambda value: value == "coordinator"
    )
    contract: AgentTaskContract
    admission_digest: str | None = Field(default=None, exclude_if=lambda value: value is None)
    execution_binding: dict[str, Any] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    command_check: dict[str, Any] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    verification_strategy: VerificationStrategy | None = Field(
        default=None,
        exclude_if=lambda value: value is None,
        description="Service-frozen verification depth at admission; not task-granted authority.",
    )
    status: TaskStatus = "queued"
    revision: int = 1
    execution_epoch: int = 0
    baseline_snapshot_id: str | None = None
    invocation_id: str | None = None
    message: str = ""
    result: dict[str, Any] = Field(default_factory=dict)
    module_inputs: dict[PlanId, Annotated[int, Field(strict=True, ge=1)]] = Field(
        default_factory=dict, max_length=64
    )

    @property
    def guidance_revision(self) -> int:
        value = self.result.get("steering_revision", 0)
        return value if isinstance(value, int) else 0

    @property
    def retired(self) -> bool:
        return self.result.get("steering_retired") is True


def needs_task_acceptance(task: AgentTask) -> bool:
    """The verification pipeline owns check results; assignment acceptance stays explicit."""
    if task.retired and task.status == "cancelled":
        return False
    if task.managed_by == "verification":
        return task.status in {"queued", "running", "cancelling", "unknown"}
    return task.status != "accepted"


TaskMessageKind = Literal["clarification", "context", "guidance"]


class AgentTaskMessage(StrictModel):
    id: str
    task_id: str
    sequence: int
    sender: Literal["user", "coordinator"]
    kind: TaskMessageKind
    content: str
    created_at: str
    delivered: bool = False


class AgentTaskMessageCreate(StrictModel):
    expected_revision: int = Field(ge=1)
    expected_generation: int = Field(ge=1)
    client_message_id: str = Field(min_length=1, max_length=200)
    kind: TaskMessageKind = "context"
    content: str = Field(min_length=1, max_length=32768)


class AgentTaskCancel(StrictModel):
    expected_revision: int = Field(ge=1)
    expected_generation: int = Field(ge=1)


class AgentTaskSummary(AgentTask):
    pending_message_count: int = 0
    message_cursor: int = 0


class AgentTaskPage(StrictModel):
    items: list[AgentTaskSummary]


class AgentTaskMessagePage(StrictModel):
    items: list[AgentTaskMessage]
    cursor: int = 0
    next_cursor: int | None = None
