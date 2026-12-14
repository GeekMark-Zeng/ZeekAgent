"""Observed model-input context and immutable source identities."""

from typing import Literal

from pydantic import Field

from zeekagent.domain.models import Diagnostic, PositiveInt, ReasoningEffort, StrictModel
from zeekagent.domain.operations import Digest
from zeekagent.domain.resources import Resource
from zeekagent.domain.runs import CheckpointRef, NonnegativeInt, Usage


class ContextSource(StrictModel):
    id: str
    version: PositiveInt
    digest: Digest


class Context(Resource):
    kind: Literal["observed", "projection"] = "observed"
    session_id: str
    invocation_id: str | None = None
    attempt_id: str | None = None
    context_epoch: NonnegativeInt
    model_ref: str | None = None
    message_ids: list[str]
    memory_ids: list[str] = Field(default_factory=list)
    skill_names: list[str] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)
    max_input_tokens: PositiveInt | None = None
    context_window_tokens: PositiveInt | None = None
    max_output_tokens: PositiveInt | None = None
    reasoning_effort: ReasoningEffort | None = None
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    memory_sources: list[ContextSource] = Field(default_factory=list)
    message_sources: list[ContextSource] = Field(default_factory=list)
    agent_sources: list[ContextSource] = Field(default_factory=list)
    skill_sources: list[ContextSource] = Field(default_factory=list)
    instruction_sources: list[ContextSource] = Field(default_factory=list)
    checkpoint_sources: list[CheckpointRef] = Field(default_factory=list)
    input_digest: Digest
    estimated_input_tokens: NonnegativeInt | None = None


class ContextClear(StrictModel):
    expected_context_version: PositiveInt


class ContextHistoryPage(StrictModel):
    items: list[Context]
    next_version: NonnegativeInt
    has_more: bool


class ContextClearResult(StrictModel):
    context: Context
    effective_at: Literal["now", "next_turn"]
    source_context_id: str


class SessionContextWindow(StrictModel):
    session_id: str
    run_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    context_epoch: NonnegativeInt
    context_version: NonnegativeInt
    status: Literal["ready", "unavailable"]
    model_ref: str | None = None
    estimated_input_tokens: NonnegativeInt | None = None
    conversation_tokens: NonnegativeInt | None = None
    system_tokens: NonnegativeInt | None = None
    tool_tokens: NonnegativeInt | None = None
    context_window_tokens: PositiveInt | None = None
    output_reserve_tokens: PositiveInt | None = None
    input_capacity_tokens: PositiveInt | None = None
    compression_threshold_tokens: NonnegativeInt | None = None
    error_margin_tokens: NonnegativeInt | None = None
    expected_growth_tokens: NonnegativeInt | None = None
    compaction_recommended: bool = False
    context_window_kind: Literal["shared", "input"] = "shared"
    remaining_tokens: NonnegativeInt | None = None
    automatic_compression: bool
    overhead_observed: bool = False
    diagnostics: list[Diagnostic] = Field(default_factory=list)
