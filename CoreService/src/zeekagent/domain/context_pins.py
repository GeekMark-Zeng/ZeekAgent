"""Versioned pin selections with explicit complete tool-group expansion."""

from pydantic import Field, field_validator

from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString
from zeekagent.domain.runs import NonnegativeInt


class ContextPinsUpdate(StrictModel):
    message_ids: list[NonemptyString] = Field(max_length=10000)

    @field_validator("message_ids")
    @classmethod
    def unique_ids(cls, value: list[str]) -> list[str]:
        if len(value) != len(set(value)):
            raise ValueError("Pinned message IDs must be unique.")
        return value


class ContextPins(StrictModel):
    version: PositiveInt
    context_epoch: NonnegativeInt
    message_ids: list[str]
    requested_message_ids: list[str]
    excluded_message_ids: list[str] = Field(default_factory=list)
    message_sources: list[ContextSource] = Field(default_factory=list)
    estimated_tokens: NonnegativeInt
