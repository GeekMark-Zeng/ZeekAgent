"""Stable event identities and metadata, independent of framework stream sequence."""

from datetime import datetime
from typing import Literal

from pydantic import Field, JsonValue

from zeekagent.domain.models import PositiveInt, StrictModel

EventName = Literal[
    "run.created",
    "run.status",
    "run.finished",
    "run.recovery.changed",
    "attempt.started",
    "attempt.finished",
    "message.delta",
    "reasoning.delta",
    "message.completed",
    "message.failed",
    "tool_call.delta",
    "tool.execution",
    "subagent.event",
    "workflow.node",
    "phase.change",
    "approval.request",
    "approval.resolved",
    "input.request",
    "input.accepted",
    "input.applied",
    "checkpoint.confirmed",
    "recovery.required",
    "token.usage",
    "context.changed",
    "context.compressed",
    "memory.changed",
    "changeset.changed",
    "files.changed",
    "artifact.created",
    "job.status",
    "process.status",
    "process.output",
    "mcp.status",
    "configuration.changed",
    "hyper.context.recorded",
    "hyper.dispatch.changed",
    "hyper.objective.changed",
    "hyper.input.changed",
    "hyper.conversation.changed",
    "hyper.task.changed",
    "hyper.notification.published",
    "hyper.notification.changed",
]


class EventDraft(StrictModel):
    type: EventName
    payload: dict[str, JsonValue]
    session_id: str | None = None
    turn_id: str | None = None
    run_id: str | None = None
    job_id: str | None = None
    generation: PositiveInt | None = None
    invocation_id: str | None = None
    attempt_id: str | None = None


class StoredEvent(EventDraft):
    schema_version: Literal["1.0"] = "1.0"
    event_id: str
    sequence: PositiveInt
    timestamp: datetime


class EventPosition(StrictModel):
    """A read boundary for invalidation only, never a signed replay cursor."""

    database_epoch: str = Field(min_length=1, max_length=256)
    sequence: int = Field(ge=0)


class SnapshotPage(StrictModel):
    items: list[dict[str, JsonValue]] = Field(default_factory=list)
    next_cursor: str | None = None
    snapshot_cursor: str
