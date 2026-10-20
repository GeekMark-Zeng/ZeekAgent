"""Public invocation and execution-attempt resources."""

from typing import Literal

from pydantic import Field, JsonValue

from zeekagent.domain.models import Diagnostic, PositiveInt
from zeekagent.domain.output_rates import ModelOutputPerformance
from zeekagent.domain.resources import NonemptyString, Page, Resource
from zeekagent.domain.runs import NonnegativeInt, PhaseSummary, RunStatus, Usage


class Invocation(Resource):
    run_id: NonemptyString
    parent_id: NonemptyString | None = None
    kind: Literal["main_agent", "subagent", "command_check", "workflow"]
    agent_ref: str | None = None
    task_id: str | None = None
    title: str | None = None
    depth: NonnegativeInt = 0
    generation: PositiveInt
    status: RunStatus = "running"
    model_ref: str | None = None
    summary: str | None = None
    structured_result: dict[str, JsonValue] | None = None
    input_snapshot_id: NonemptyString | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    output_snapshot_id: NonemptyString | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    output_integrated: bool = Field(default=False, exclude_if=lambda value: not value)
    phases: list[PhaseSummary] = Field(default_factory=list, exclude_if=lambda value: not value)
    artifact_ids: list[str] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    debug_capabilities: list[Literal["events", "context", "state", "node_breakpoints"]] = Field(
        default_factory=list
    )

    @property
    def is_nested(self) -> bool:
        return self.parent_id is not None or self.kind == "subagent"


class Attempt(Resource):
    run_id: NonemptyString
    invocation_id: NonemptyString | None = None
    parent_attempt_id: NonemptyString | None = None
    kind: Literal["graph", "model", "tool"]
    attempt_number: PositiveInt
    model_ref: str | None = None
    status: Literal["running", "succeeded", "failed", "cancelled"] = "running"
    error: Diagnostic | None = None
    output_performance: ModelOutputPerformance | None = None


class InvocationPage(Page[Invocation]):
    pass


class AttemptPage(Page[Attempt]):
    pass
