"""Public checkpoint metadata without exposing serialized graph state."""

from pydantic import Field

from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import Page
from zeekagent.domain.runs import CheckpointRef, NonnegativeInt


class Checkpoint(StrictModel):
    checkpoint_ref: CheckpointRef
    source_run_id: str
    generation: PositiveInt
    recoverable: bool
    reason: str | None = None
    superstep: NonnegativeInt
    protected_by: list[str] = Field(default_factory=list)


class CheckpointPage(Page[Checkpoint]):
    """Frozen metadata from retained root execution checkpoints."""
