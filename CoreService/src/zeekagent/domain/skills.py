"""Skill resources use the public format and never grant execution permissions."""

from typing import Annotated, Any, ClassVar, Self

from pydantic import Field, StrictBool, field_validator, model_validator

from zeekagent.domain.configuration import ResourceSource, WriteScope
from zeekagent.domain.file_snapshots import SnapshotBlob, validate_snapshot_path
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.resources import Page, PatchModel, Resource, _nonnullable_schema

SkillName = Annotated[
    str, Field(min_length=1, max_length=64, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
]


class SkillDefinition(StrictModel):
    name: SkillName
    description: Annotated[str, Field(min_length=1, max_length=1024)]
    body: str
    license: str | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )
    compatibility: Annotated[str, Field(min_length=1, max_length=500)] | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )
    metadata: dict[str, str] = Field(default_factory=dict)
    allowed_tools: list[str] = Field(default_factory=list)
    when_to_use: str | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )

    @model_validator(mode="after")
    def nonblank_description(self) -> Self:
        if not self.description.strip():
            raise ValueError("Skill descriptions cannot be blank.")
        if any(not value.strip() for value in self.allowed_tools):
            raise ValueError("Skill tool declarations cannot be blank.")
        return self

    @model_validator(mode="before")
    @classmethod
    def optional_values_are_not_null(cls, value: Any) -> Any:
        if isinstance(value, dict) and any(
            field in value and value[field] is None
            for field in ("license", "compatibility", "when_to_use")
        ):
            raise ValueError("Omit optional skill strings rather than setting them to null.")
        return value


class Skill(Resource):
    definition: SkillDefinition
    source: ResourceSource
    enabled: StrictBool
    resource_paths: list[str]
    overridden_sources: list[ResourceSource] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class FrozenSkill(StrictModel):
    skill: Skill
    resources: dict[str, SnapshotBlob] = Field(default_factory=dict)

    @model_validator(mode="after")
    def resource_set_matches(self) -> Self:
        if set(self.resources) != set(self.skill.resource_paths):
            raise ValueError("Frozen skill assets must match the declared resource paths.")
        for path in self.resources:
            validate_snapshot_path(path)
        return self


class SkillCreate(StrictModel):
    definition: SkillDefinition
    write_scope: WriteScope
    enabled: StrictBool = True


class SkillPatch(PatchModel):
    nullable_fields: ClassVar[frozenset[str]] = frozenset()
    definition: SkillDefinition | None = None
    enabled: StrictBool | None = None


class SkillValidation(StrictModel):
    definition: SkillDefinition
    directory_name: str | None = Field(default=None, json_schema_extra=_nonnullable_schema)

    @field_validator("directory_name", mode="before")
    @classmethod
    def directory_is_not_explicitly_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit directory_name instead of setting it to null.")
        return value


SkillPage = Page[Skill]
