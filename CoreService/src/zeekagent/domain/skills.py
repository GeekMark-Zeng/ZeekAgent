"""Skill resources use the public format and never grant execution permissions."""

from typing import Annotated, Any, ClassVar, Self

from pydantic import Field, StrictBool, model_validator

from zeekagent.domain.configuration import ResourceSource, WriteScope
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
    directory_name: str | None = None


SkillPage = Page[Skill]
