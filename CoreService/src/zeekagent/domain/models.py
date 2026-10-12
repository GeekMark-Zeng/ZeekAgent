"""Shared, strict public data types."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

PositiveInt = Annotated[int, Field(strict=True, ge=1)]
ReasoningEffort = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True, allow_inf_nan=False)


class Limits(StrictModel):
    subagents_per_run: PositiveInt = 5
    concurrent_model_requests: PositiveInt = 10
    tool_timeout_seconds: PositiveInt = 120
    run_active_seconds: PositiveInt = 3600
    event_retention_days: PositiveInt = 7
    checkpoints_per_thread: PositiveInt = 100
    database_backups: PositiveInt = 5


class SearchSettings(StrictModel):
    provider: Literal["tavily", "brave"] = "tavily"
    credential_ref: Annotated[str, Field(min_length=1)] | None = None
    enabled: bool = True


class MemorySettings(StrictModel):
    embedding_provider_ref: Annotated[str, Field(min_length=1)] | None = None
    automatic_extraction: bool = False
    extraction_model_ref: str | None = None
    top_k: PositiveInt = 5
    retrieval_enabled: bool = True
    max_injected_tokens: PositiveInt = 2048


class Diagnostic(StrictModel):
    code: str
    message: str
    severity: Literal["error", "warning", "info"]
    path: str | None = None
    details: dict[str, JsonValue] = Field(default_factory=dict)


class Health(StrictModel):
    status: Literal["ok", "degraded", "unavailable"]
    service_version: str
    storage: Literal["ready", "unavailable"]
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class Capabilities(StrictModel):
    api_version: Literal["v1"] = "v1"
    openapi_version: Literal["3.1.0"] = "3.1.0"
    workflow_node_types: list[Literal["agent", "branch", "approval", "mcp_tool", "subgraph"]] = (
        Field(default_factory=list)
    )
    execution_backends: list[Literal["trusted_local", "isolated"]] = Field(default_factory=list)
    pty: Literal[False] = False
    client_authentication: Literal["none"] = "none"
    limits: Limits = Field(default_factory=Limits)
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    implemented_operations: list[str] = Field(default_factory=list)
