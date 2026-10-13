"""Public memory resources with explicit scope and independent retention semantics."""

from typing import Annotated, Any, Literal, Self

from pydantic import ConfigDict, Field, StrictBool, model_validator

from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.resources import (
    NonemptyString,
    Page,
    PatchModel,
    Resource,
    _nonnullable_schema,
)
from zeekagent.domain.runs import Usage

MemoryScope = Literal["user", "workspace"]
MemoryCategory = Literal["preference", "structure", "decision", "constraint"]
MemoryStatus = Literal["active", "superseded", "expired"]
WORKSPACE_REQUIRED: dict[str, Any] = {
    "allOf": [
        {
            "if": {"properties": {"scope": {"const": "workspace"}}, "required": ["scope"]},
            "then": {
                "required": ["workspace_id"],
                "properties": {"workspace_id": {"type": "string", "minLength": 1}},
            },
        }
    ]
}


class Memory(Resource):
    scope: MemoryScope
    scope_id: NonemptyString
    content: str
    category: MemoryCategory
    confidence: Annotated[float, Field(ge=0, le=1)]
    source_ids: list[str]
    source_digest: str | None = None
    never_forget: StrictBool
    status: MemoryStatus
    supersedes: str | None = None


class MemoryCreate(StrictModel):
    model_config = ConfigDict(json_schema_extra=WORKSPACE_REQUIRED)
    scope: MemoryScope | None = Field(default=None, json_schema_extra=_nonnullable_schema)
    workspace_id: NonemptyString | None = None
    session_id: NonemptyString | None = None
    content: NonemptyString
    category: MemoryCategory
    never_forget: StrictBool = False

    @model_validator(mode="after")
    def explicit_workspace_exists(self) -> Self:
        if self.scope == "workspace" and self.workspace_id is None:
            raise ValueError("An explicit workspace scope requires workspace_id.")
        if "scope" in self.model_fields_set and self.scope is None:
            raise ValueError("An explicit memory scope cannot be null.")
        return self


class MemoryPatch(PatchModel):
    content: NonemptyString | None = None
    category: MemoryCategory | None = None
    never_forget: StrictBool | None = None
    status: MemoryStatus | None = None


class MemorySearch(StrictModel):
    model_config = ConfigDict(json_schema_extra=WORKSPACE_REQUIRED)
    query: NonemptyString
    scope: MemoryScope
    workspace_id: NonemptyString | None = None
    mode: Literal["auto", "keyword", "semantic"] = "auto"
    limit: Annotated[int, Field(strict=True, ge=1, le=100)] = 5

    @model_validator(mode="after")
    def workspace_is_specified(self) -> Self:
        if self.scope == "workspace" and self.workspace_id is None:
            raise ValueError("Workspace search requires workspace_id.")
        return self


class MemorySearchItem(StrictModel):
    memory: Memory
    score: float | None


class MemorySearchResult(StrictModel):
    mode: Literal["keyword", "semantic"]
    items: list[MemorySearchItem]
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    usage: Usage = Field(default_factory=Usage)


MemoryPage = Page[Memory]
