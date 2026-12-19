"""Run identity, lifecycle, usage, and safe-boundary input contracts."""

from typing import Annotated, Any, Literal, Self

from pydantic import ConfigDict, Field, JsonValue, model_validator

from zeekagent.domain.agents import AgentBinding, AgentDefinition
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.harness import HarnessMode, HarnessPolicy, HarnessSource
from zeekagent.domain.mcp import McpToolBinding
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.pipeline import IntentDecision
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.resources import (
    Message,
    NonemptyString,
    Page,
    Resource,
    UserInput,
    _nonnullable_schema,
)
from zeekagent.domain.tool_permissions import RunExecutionLimit
from zeekagent.domain.verification_policy import VerificationPolicyTarget
from zeekagent.domain.workflow_resources import WorkflowRunBinding, WorkflowToolBinding

RunStatus = Literal[
    "queued",
    "running",
    "waiting_approval",
    "waiting_input",
    "paused",
    "cancelling",
    "cancelled",
    "failed",
    "succeeded",
    "recovery_required",
]
TERMINAL_STATUSES = frozenset({"cancelled", "failed", "succeeded"})
PhaseName = Literal["context", "intent", "execute", "verify", "fix", "response"]
NonnegativeInt = Annotated[int, Field(strict=True, ge=0)]


class Usage(StrictModel):
    input_tokens: NonnegativeInt | None = None
    output_tokens: NonnegativeInt | None = None
    total_tokens: NonnegativeInt | None = None
    cache_read_tokens: NonnegativeInt | None = Field(default=None, exclude_if=lambda v: v is None)
    cache_creation_tokens: NonnegativeInt | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    reasoning_tokens: NonnegativeInt | None = Field(default=None, exclude_if=lambda v: v is None)
    cost_amount: float | None = Field(default=None, ge=0)
    currency: str | None = None
    estimated: bool = False
    source: Literal["provider", "local_estimate", "unavailable"] = "unavailable"


class PhaseSummary(StrictModel):
    phase: PhaseName
    generation: PositiveInt | None = None
    iteration: NonnegativeInt = 0
    status: Literal["started", "completed", "skipped", "failed"]
    reason: str | None = None
    usage: Usage = Field(default_factory=Usage)
    details: dict[str, JsonValue] = Field(default_factory=dict)
    intent: IntentDecision | None = None


class CheckpointRef(StrictModel):
    thread_id: NonemptyString
    checkpoint_ns: str
    checkpoint_id: NonemptyString
    graph_version: str
    config_digest: str


class TurnCreate(StrictModel):
    harness_mode: HarnessMode | None = Field(default=None, exclude_if=lambda value: value is None)
    input: UserInput
    verification_policy_target: VerificationPolicyTarget | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    verification_strategy: Literal["standard", "goal"] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    development_action: Literal["auto", "new", "continue"] = "auto"
    development_id: NonemptyString | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    model_ref: str | None = None
    busy_action: Literal["reject", "queue"] = "queue"


class Run(Resource):
    harness_mode: HarnessMode | None = Field(default=None, exclude_if=lambda value: value is None)
    harness_mode_source: HarnessSource | None = Field(default=None, exclude_if=lambda v: v is None)
    pending_hyper_adoption: NonemptyString | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    execution_limit_ref: NonemptyString | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    execution_limit: RunExecutionLimit | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    turn_id: NonemptyString
    session_id: NonemptyString
    development_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    status: RunStatus
    reason: str | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )
    awaiting_children: bool = Field(default=False, exclude_if=lambda value: not value)
    generation: PositiveInt = 1
    thread_id: NonemptyString
    workflow_version_id: NonemptyString | None = None
    config_digest: str
    graph_version: str
    elapsed_ms: NonnegativeInt = 0
    prior_elapsed_ms: NonnegativeInt = Field(default=0, exclude_if=lambda value: value == 0)
    checkpoint_ref: CheckpointRef | None = None
    checkpoint_sync: Literal["unverified", "confirmed", "mismatch"] = "unverified"
    pending_input_ids: list[str] = Field(default_factory=list)
    pending_approval_ids: list[str] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    origin_run_id: NonemptyString | None = None
    retry_of_run_id: NonemptyString | None = None
    phases: list[PhaseSummary] = Field(default_factory=list)


class RunAccepted(StrictModel):
    harness_selection_applied: bool = Field(default=False, exclude_if=lambda v: not v)
    turn_id: NonemptyString
    run_id: NonemptyString
    status: RunStatus
    generation: PositiveInt
    version: PositiveInt
    links: dict[str, str]


class RunCancel(StrictModel):
    expected_version: PositiveInt
    expected_generation: PositiveInt
    reason: str = "Cancelled by the user."


class TurnRetry(StrictModel):
    retry_of_run_id: NonemptyString
    model_ref: str | None = None


class RunInputCreate(StrictModel):
    model_config = ConfigDict(
        json_schema_extra={
            "allOf": [
                {
                    "if": {"properties": {"kind": {"const": "answer"}}, "required": ["kind"]},
                    "then": {
                        "required": ["question_id"],
                        "properties": {
                            "input": {
                                "properties": {
                                    "mentioned_agents": {"maxItems": 0},
                                    "selected_skill_ids": {"maxItems": 0},
                                }
                            }
                        },
                    },
                }
            ]
        }
    )
    kind: Literal["steer", "answer"]
    input: UserInput
    expected_generation: PositiveInt
    question_id: NonemptyString | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )

    @model_validator(mode="before")
    @classmethod
    def question_is_not_null(cls, value: Any) -> Any:
        if isinstance(value, dict) and "question_id" in value and value["question_id"] is None:
            raise ValueError("The question_id field cannot be null.")
        return value

    @model_validator(mode="after")
    def answer_has_a_question(self) -> Self:
        if self.kind == "answer" and self.question_id is None:
            raise ValueError("An answer requires question_id.")
        if self.kind == "steer" and self.question_id is not None:
            raise ValueError("Steering cannot answer a question.")
        if self.kind == "answer" and (self.input.mentioned_agents or self.input.selected_skill_ids):
            raise ValueError(
                "Use a steering input to select skills or specialists; "
                "answers only resolve questions."
            )
        return self


class RunInput(Resource):
    run_id: NonemptyString
    kind: Literal["steer", "answer"]
    status: Literal["pending", "applied", "rejected", "superseded"] = "pending"
    expected_generation: PositiveInt
    applied_generation: PositiveInt | None = None
    input: UserInput
    question_id: NonemptyString | None = None


class RunConfiguration(StrictModel):
    harness: HarnessPolicy | None = Field(default=None, exclude_if=lambda v: v is None)
    execution_limit: RunExecutionLimit | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    verification_policy: dict[str, JsonValue] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    development_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    development_epoch: PositiveInt | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    delegation_task_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    delegation_epoch: PositiveInt | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    delegation_worker_owner: str | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    delegation_worker_token: PositiveInt | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    baseline_snapshot_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    model_ref: str | None
    execution_mode: Literal["trusted_local", "isolated"]
    workspace_id: str | None
    context_epoch: NonnegativeInt
    limits: dict[str, JsonValue]
    model_binding: ModelBinding | None = None
    fallback_bindings: list[ModelBinding] = Field(default_factory=list)
    source_digests: dict[str, str] = Field(default_factory=dict)
    search: dict[str, JsonValue] = Field(default_factory=dict)
    web: dict[str, JsonValue] = Field(default_factory=dict)
    sandbox: dict[str, JsonValue] = Field(default_factory=dict)
    agent_binding: AgentBinding | None = None
    task_binding: dict[str, Any] | None = None
    task_scope_required: bool = True
    required_delegations: list[str] = Field(default_factory=list)
    pipeline: dict[str, JsonValue] = Field(default_factory=dict)
    context: dict[str, JsonValue] = Field(default_factory=dict)
    summary_binding: ModelBinding | None = None
    summary_fallback_bindings: list[ModelBinding] = Field(default_factory=list)
    manual_summary_ids: list[str] = Field(default_factory=list, exclude_if=lambda value: not value)
    extraction_binding: ModelBinding | None = None
    extraction_fallback_bindings: list[ModelBinding] = Field(default_factory=list)
    replay_preview_id: str | None = None
    intent_binding: ModelBinding | None = None
    intent_fallback_bindings: list[ModelBinding] = Field(default_factory=list)
    parent_agent_binding: AgentBinding | None = None
    ancestor_agent_bindings: list[AgentBinding] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    workflow_parent: bool = Field(default=False, exclude_if=lambda value: not value)
    execution_scope_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    workflow_write_scope: dict[str, Any] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    delegated_write_paths: list[str] | None = None
    memory: dict[str, JsonValue] = Field(default_factory=dict)
    skills: list[dict[str, JsonValue]] = Field(default_factory=list)
    mcp_tools: list[McpToolBinding] = Field(default_factory=list)
    tool_permissions: dict[str, JsonValue] | None = None
    frozen_skill_resources: dict[str, dict[str, SnapshotBlob]] = Field(
        default_factory=dict, exclude_if=lambda value: not value
    )
    workflow: WorkflowRunBinding | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    workflow_tools: list[WorkflowToolBinding] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )

    @property
    def single_agent(self) -> bool:
        return self.harness is not None and self.harness.single_agent

    @property
    def tracks_workflow_guidance(self) -> bool:
        return bool(self.workflow_tools)

    @property
    def inline_workflow_guidance(self) -> bool:
        return self.workflow is not None or self.workflow_parent

    @property
    def execution_definition(self) -> AgentDefinition | None:
        if self.task_binding is not None:
            from zeekagent.domain.task_execution import TaskExecutionBinding

            return TaskExecutionBinding.model_validate(self.task_binding).definition
        return self.agent_binding.definition if self.agent_binding else None

    @property
    def agent_ref(self) -> str:
        if self.task_binding is not None:
            return "task:" + str(self.task_binding["task_id"])
        return (
            self.agent_binding.source.qualified_name if self.agent_binding else "builtin:zeekagent"
        )


class RunPage(Page[Run]):
    pass


class RunQuestion(Resource):
    run_id: NonemptyString
    generation: PositiveInt
    status: Literal["pending", "answer_received", "answered", "superseded", "cancelled"]
    prompt: str
    input_schema: dict[str, JsonValue]
    reason: str
    input_id: NonemptyString | None = None


class RunQuestionPage(Page[RunQuestion]):
    pass


class RunInputPage(Page[RunInput]):
    pass


class RunSnapshot(StrictModel):
    snapshot_version: PositiveInt
    snapshot_cursor: str
    run: Run
    messages: list[Message]
    questions: list[RunQuestion]
    inputs: list[RunInput]
    approvals: list[dict[str, JsonValue]] = Field(default_factory=list)
    invocations: list[dict[str, JsonValue]] = Field(default_factory=list)
    checkpoint_sync: Literal["unverified", "confirmed", "mismatch"]
    page_links: dict[str, str] = Field(default_factory=dict)
