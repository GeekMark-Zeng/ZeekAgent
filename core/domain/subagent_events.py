"""Strict public variants for subagent invocation, supervision, and mailbox events."""

from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from zeekagent.domain.agent_tasks import TaskStatus
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.runs import RunStatus

EventId = Annotated[str, Field(min_length=1, max_length=256)]


class SubagentInvocationEventPayload(StrictModel):
    kind: Literal["invocation"] = "invocation"
    invocation_id: EventId
    parent_invocation_id: EventId | None
    agent_name: str | None
    status: RunStatus
    summary: str | None
    context_url: str


class SubagentTaskEventPayload(StrictModel):
    kind: Literal["task"] = "task"
    action: Literal["cancel_requested"]
    task_id: EventId
    development_id: EventId
    status: TaskStatus
    revision: PositiveInt


class SubagentMessageEventPayload(StrictModel):
    kind: Literal["message"] = "message"
    action: Literal["message_queued", "message_delivered"]
    task_id: EventId
    development_id: EventId
    message_id: EventId | None
    message_cursor: PositiveInt

    @model_validator(mode="after")
    def delivery_identity(self) -> Self:
        if (self.action == "message_queued") != (self.message_id is not None):
            raise ValueError("Queued events identify one message; delivery confirms a cursor.")
        return self


SubagentEventPayload = Annotated[
    SubagentInvocationEventPayload | SubagentTaskEventPayload | SubagentMessageEventPayload,
    Field(discriminator="kind"),
]
