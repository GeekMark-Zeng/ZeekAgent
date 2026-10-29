"""Validated package values passed to capability installers."""

from typing import Literal

from pydantic import Field, JsonValue

from zeekagent.domain.installations import PluginRequirements
from zeekagent.domain.models import Diagnostic, StrictModel


class PackageComponent(StrictModel):
    kind: Literal["skill", "mcp", "workflow"]
    name: str
    path: str
    definition: dict[str, JsonValue]
    resource_paths: list[str] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class PackageDefinition(StrictModel):
    kind: Literal["skill", "plugin"]
    name: str
    version: str
    description: str
    digest: str
    components: list[PackageComponent]
    requirements: PluginRequirements = Field(default_factory=PluginRequirements)
    permissions: list[str] = Field(default_factory=list)
    executable_paths: list[str] = Field(default_factory=list)
