"""Public checkpoint metadata without exposing serialized graph state."""

from typing import Annotated, Literal

from pydantic import AwareDatetime, Field

from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import Page
from zeekagent.domain.runs import CheckpointRef, NonnegativeInt

CheckpointPosition = Literal[
    "context",
    "intent",
    "implementation",
    "coordination",
    "verification",
    "repair",
    "prepare_response",
    "response",
    "conclusion",
    "complete",
    "workflow",
]


class Checkpoint(StrictModel):
    checkpoint_ref: CheckpointRef
    source_run_id: str
    generation: PositiveInt
    recoverable: bool
    reason: str | None = None
    superstep: NonnegativeInt
    saved_at: AwareDatetime | None = None
    turn_number: PositiveInt | None = None
    task_excerpt: Annotated[str, Field(max_length=160)] | None = None
    position: CheckpointPosition | None = None
    evidence_round: PositiveInt | None = None
    outcome_counts: dict[Literal["passed", "blocked", "failed"], NonnegativeInt] = Field(
        default_factory=dict
    )
    changed_paths: Annotated[list[str], Field(max_length=4)] = Field(default_factory=list)
    changed_path_count: NonnegativeInt = 0
    recorded_nodes: Annotated[list[Annotated[str, Field(max_length=160)]], Field(max_length=4)] = (
        Field(default_factory=list)
    )
    recorded_node_count: NonnegativeInt = 0
    protected_by: list[str] = Field(
        default_factory=list,
        description="Retaining resource IDs or reserved retention:<reason> markers.",
    )


class CheckpointPage(Page[Checkpoint]):
    """Frozen metadata from retained root execution checkpoints."""


CheckpointSection = Literal["paths", "passed", "blocked", "failed"]


class CheckpointCriterion(StrictModel):
    check: str
    requirement: str | None
    evidence: str | None


class CheckpointDetails(StrictModel):
    session_id: str
    source_run_id: str
    checkpoint_id: str
    section: CheckpointSection
    total: NonnegativeInt
    next_offset: NonnegativeInt | None
    paths: list[str]
    items: list[CheckpointCriterion]
