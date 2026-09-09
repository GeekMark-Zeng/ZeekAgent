"""Explicit scoped index rebuild requests and resumable source selections."""

from typing import Literal, Self

from pydantic import ConfigDict, Field, model_validator

from zeekagent.domain.memories import WORKSPACE_REQUIRED, MemoryScope
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.providers import Provider
from zeekagent.domain.resources import NonemptyString
from zeekagent.domain.runs import NonnegativeInt, Usage

IndexName = Literal["memory_keyword", "memory_semantic"]


class IndexRebuild(StrictModel):
    model_config = ConfigDict(
        json_schema_extra={
            "allOf": [
                *WORKSPACE_REQUIRED["allOf"],
                {
                    "if": {"properties": {"scope": {"const": "user"}}},
                    "then": {"properties": {"workspace_id": {"type": "null"}}},
                },
            ]
        }
    )
    index_name: IndexName
    scope: MemoryScope = "user"
    workspace_id: NonemptyString | None = None

    @model_validator(mode="after")
    def scoped_workspace(self) -> Self:
        if (self.scope == "workspace") != (self.workspace_id is not None):
            raise ValueError("Workspace scope requires workspace_id; user scope omits it.")
        return self


class IndexRebuildPayload(IndexRebuild):
    provider: Provider | None = None
    provider_id: str | None = None
    sources: list[tuple[NonemptyString, PositiveInt]] | None = None
    cursor: NonnegativeInt = 0
    items_indexed: NonnegativeInt = 0
    items_skipped: NonnegativeInt = 0
    usage: Usage = Field(default_factory=Usage)
    usage_observed: bool = False
    usage_complete: bool = True

    @model_validator(mode="after")
    def frozen_target_and_cursor(self) -> Self:
        if self.index_name == "memory_semantic" and (
            self.provider is None or self.provider_id != self.provider.id
        ):
            raise ValueError("Semantic rebuilds require their frozen provider identity.")
        if self.sources is not None and self.cursor > len(self.sources):
            raise ValueError("The index cursor exceeds its frozen source selection.")
        return self


class IndexRebuildCancel(StrictModel):
    expected_version: PositiveInt
