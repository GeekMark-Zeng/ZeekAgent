"""Typed built-in commands and completion metadata for UI-independent clients."""

from typing import Literal

from pydantic import Field, JsonValue, model_validator

from zeekagent.domain.configuration import ResourceSource
from zeekagent.domain.exports import ExportFormat, ExportOptions
from zeekagent.domain.models import Diagnostic, PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString, Page, _nonnullable_schema

CommandName = Literal[
    "model",
    "tree",
    "fork",
    "export",
    "clear",
    "help",
    "agents",
    "skills",
    "mcp",
    "permissions",
    "goal",
]
CatalogKind = Literal["agents", "models", "skills", "mcp", "commands"]


class EmptyArguments(StrictModel):
    pass


class ModelArguments(StrictModel):
    model_ref: NonemptyString


class ForkArguments(StrictModel):
    message_id: NonemptyString | None = None


class HelpArguments(StrictModel):
    command: str | None = None


class GoalArguments(StrictModel):
    action: Literal["on", "off", "status"] = "status"
    development_id: NonemptyString
    run_id: NonemptyString | None = None
    expected_generation: PositiveInt | None = None
    expected_policy_revision: int | None = Field(default=None, ge=0, strict=True)

    @model_validator(mode="after")
    def versioned_change(self) -> "GoalArguments":
        if self.action != "status" and any(
            value is None
            for value in (self.run_id, self.expected_generation, self.expected_policy_revision)
        ):
            raise ValueError("Goal changes require run_id, generation and policy revision.")
        return self


class ExportArguments(ExportOptions):
    format: ExportFormat = "markdown"


ARGUMENTS: dict[str, type[StrictModel]] = {
    "model": ModelArguments,
    "tree": EmptyArguments,
    "fork": ForkArguments,
    "export": ExportArguments,
    "clear": EmptyArguments,
    "help": HelpArguments,
    "agents": EmptyArguments,
    "skills": EmptyArguments,
    "mcp": EmptyArguments,
    "permissions": EmptyArguments,
    "goal": GoalArguments,
}
SESSION_COMMANDS = frozenset({"model", "tree", "fork", "export", "clear", "goal"})
VERSIONED_COMMANDS = frozenset({"model", "clear"})


class CommandExecute(StrictModel):
    name: CommandName
    args: dict[str, JsonValue]
    session_id: NonemptyString | None = None
    expected_version: PositiveInt | None = Field(
        default=None, json_schema_extra=_nonnullable_schema
    )

    @model_validator(mode="after")
    def validate_arguments(self) -> "CommandExecute":
        ARGUMENTS[self.name].model_validate(self.args)
        if any(value is None for value in self.args.values()):
            raise ValueError("Command arguments cannot be null.")
        if self.name in SESSION_COMMANDS and self.session_id is None:
            raise ValueError("This command requires session_id.")
        if self.name in VERSIONED_COMMANDS and self.expected_version is None:
            raise ValueError("This command requires expected_version for its target resource.")
        if "expected_version" in self.model_fields_set and self.expected_version is None:
            raise ValueError("expected_version cannot be null.")
        return self


class Command(StrictModel):
    name: str
    description: str
    argument_schema: dict[str, JsonValue]
    available: bool


class CommandResult(StrictModel):
    kind: Literal["data", "run", "job", "preview"] = "data"
    data: JsonValue
    resource_url: str | None = None


class CatalogItem(StrictModel):
    id: str
    name: str
    description: str
    qualified_name: str | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )
    available: bool
    source: ResourceSource | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class CommandPage(Page[Command]):
    pass


class CatalogPage(Page[CatalogItem]):
    pass
