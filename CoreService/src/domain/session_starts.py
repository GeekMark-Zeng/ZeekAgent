"""Create a conversation by admitting its first message, with a generated title."""

from typing import Self

from pydantic import Field, field_validator, model_validator

from zeekagent.domain.models import ReasoningEffort, StrictModel
from zeekagent.domain.resources import ExecutionMode, NonemptyString, Session, UserInput
from zeekagent.domain.runs import RunAccepted
from zeekagent.security.permissions import PermissionLevel


class SessionFromMessage(StrictModel):
    workspace_id: NonemptyString | None
    execution_mode: ExecutionMode
    input: UserInput
    mode: NonemptyString | None = Field(
        default=None,
        description="Explicit mode, or inherit the workspace/user default. "
        "Without a configured preference, use DeepBuild.",
    )
    model_ref: NonemptyString | None = None
    reasoning_effort: ReasoningEffort | None = None
    permission_level: PermissionLevel = "workspace_full"

    @model_validator(mode="after")
    def meaningful_message(self) -> Self:
        if not self.input.attachments and not any(
            block.type == "image" or block.text.strip() for block in self.input.content_blocks
        ):
            raise ValueError("The first message must contain text or an attachment")
        return self


class GeneratedSessionTitle(StrictModel):
    title: str = Field(min_length=1, max_length=80)

    @field_validator("title")
    @classmethod
    def single_line(cls, value: str) -> str:
        if not value.strip() or any(
            ord(char) < 32 or ord(char) == 127 or char in "\x85\u2028\u2029" for char in value
        ):
            raise ValueError("A title must be a nonempty single line without control characters")
        return value.strip()


class SessionStarted(StrictModel):
    session: Session
    run: RunAccepted
    title_job_id: NonemptyString | None = None
