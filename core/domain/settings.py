"""Service and workspace settings with partial nested updates and explicit provenance."""

from typing import Self

from pydantic import Field, JsonValue, field_validator, model_validator

from zeekagent.domain.configuration import ResourceSource
from zeekagent.domain.context_compression import ContextSettings
from zeekagent.domain.exports import ExportSettings
from zeekagent.domain.forks import ForkSettings
from zeekagent.domain.harness import HarnessMode
from zeekagent.domain.installations import InstallationSettings
from zeekagent.domain.models import (
    Diagnostic,
    Limits,
    MemorySettings,
    PositiveInt,
    SearchSettings,
    StrictModel,
)
from zeekagent.domain.origins import validate_origin
from zeekagent.domain.pipeline import PipelineSettings
from zeekagent.domain.resources import ExecutionMode, NonemptyString, PatchModel, Resource
from zeekagent.domain.working_copies import WorkingCopySettings


class ServiceSettings(Resource):
    harness_mode: HarnessMode = "standard"
    available_harness_modes: list[HarnessMode] = Field(
        default_factory=lambda: list[HarnessMode](("standard", "sim"))
    )
    default_model_ref: NonemptyString | None = None
    limits: Limits
    search: SearchSettings
    memory: MemorySettings
    pipeline: PipelineSettings
    context: ContextSettings
    exports: ExportSettings
    working_copies: WorkingCopySettings
    forks: ForkSettings
    installations: InstallationSettings
    allowed_origins: list[str]
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class SettingsPatch(PatchModel):
    harness_mode: HarnessMode | None = None
    nullable_fields = frozenset({"default_model_ref"})
    default_model_ref: NonemptyString | None = None
    limits: Limits | None = None
    search: SearchSettings | None = None
    memory: MemorySettings | None = None
    pipeline: PipelineSettings | None = None
    context: ContextSettings | None = None
    exports: ExportSettings | None = None
    working_copies: WorkingCopySettings | None = None
    forks: ForkSettings | None = None
    installations: InstallationSettings | None = None
    allowed_origins: list[str] | None = None

    @field_validator("allowed_origins")
    @classmethod
    def checked_origins(cls, values: list[str] | None) -> list[str] | None:
        return (
            None
            if values is None
            else list(dict.fromkeys(validate_origin(value) for value in values))
        )


class WorkspaceConfigurationPatch(PatchModel):
    harness_mode: HarnessMode | None = None
    nullable_fields = frozenset({"model_ref"})
    model_ref: NonemptyString | None = None
    execution_mode: ExecutionMode | None = None
    memory: MemorySettings | None = Field(
        default=None, json_schema_extra={"not": {"required": ["embedding_provider_ref"]}}
    )
    search: SearchSettings | None = None
    context: ContextSettings | None = None
    reset_fields: list[str] = Field(
        default_factory=list,
        max_length=32,
        description=(
            "Remove workspace overrides to inherit user settings; use paths such as memory.top_k."
        ),
    )

    @model_validator(mode="after")
    def global_embedding_only(self) -> Self:
        if self.memory is not None and "embedding_provider_ref" in self.memory.model_fields_set:
            raise ValueError("Embedding provider selection is a service setting.")
        allowed = {"model_ref", "execution_mode", "harness_mode", "memory", "search", "context"}
        for group, schema in (
            ("memory", MemorySettings),
            ("search", SearchSettings),
            ("context", ContextSettings),
        ):
            allowed.update(
                f"{group}.{key}" for key in schema.model_fields if key != "embedding_provider_ref"
            )
        changed = self.model_dump(exclude_unset=True, exclude={"reset_fields"})
        for path in self.reset_fields:
            if path not in allowed:
                raise ValueError(f"This setting cannot be reset at workspace scope: {path}")
            group, _, field = path.partition(".")
            if group in changed and (not field or field in changed[group]):
                raise ValueError(f"Do not update and reset the same setting: {path}")
        if len(set(self.reset_fields)) != len(self.reset_fields):
            raise ValueError("Reset setting paths must be unique.")
        return self


class EffectiveConfiguration(StrictModel):
    version: PositiveInt
    config_digest: str
    effective: dict[str, JsonValue]
    source_layers: list[ResourceSource]
    diagnostics: list[Diagnostic]
    inherited: dict[str, JsonValue] = Field(default_factory=dict)
    overrides: dict[str, JsonValue] = Field(default_factory=dict)


class SettingsRecord(Resource):
    scope_id: str | None
    config_digest: str
    effective: dict[str, JsonValue]
    source_layers: list[ResourceSource]
    inherited: dict[str, JsonValue] = Field(default_factory=dict)
    overrides: dict[str, JsonValue] = Field(default_factory=dict)
