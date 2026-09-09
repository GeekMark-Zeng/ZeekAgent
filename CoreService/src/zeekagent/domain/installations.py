"""Frozen package plans and strict declarative plugin manifests."""

from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import Field, StrictBool, field_validator

from zeekagent.domain.configuration import ResourceSource, WriteScope
from zeekagent.domain.models import Diagnostic, PositiveInt, StrictModel
from zeekagent.domain.operations import Digest
from zeekagent.domain.providers import http_api_url
from zeekagent.domain.resources import NonemptyString, Page, Resource
from zeekagent.domain.skills import SkillName


class LocalSource(StrictModel):
    kind: Literal["local"]
    path: NonemptyString


class GitSource(StrictModel):
    kind: Literal["git"]
    url: NonemptyString
    ref: str | None = None

    @field_validator("url")
    @classmethod
    def supported_url(cls, value: str) -> str:
        parsed = urlsplit(value)
        if (
            parsed.scheme not in {"https", "ssh", "file"}
            or parsed.password
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError(
                "Use an HTTPS, SSH, or local file Git URL without embedded credentials."
            )
        if parsed.scheme == "https" and (not parsed.hostname or parsed.username):
            raise ValueError("HTTPS repository URLs cannot contain credentials.")
        if any(character.isspace() or ord(character) < 32 for character in value):
            raise ValueError("Repository URLs cannot contain whitespace or controls.")
        return value

    @field_validator("ref")
    @classmethod
    def explicit_ref(cls, value: str | None) -> str | None:
        if value is not None and (
            not value
            or value.startswith("-")
            or any(character.isspace() or ord(character) < 32 for character in value)
        ):
            raise ValueError("Use a nonempty literal Git ref or commit.")
        return value


class ArtifactSource(StrictModel):
    kind: Literal["artifact"]
    artifact_id: NonemptyString


SourceReference = Annotated[LocalSource | GitSource | ArtifactSource, Field(discriminator="kind")]


class ImportPlanCreate(StrictModel):
    source_ref: SourceReference
    write_scope: WriteScope
    conflict_policy: Literal["reject", "rename"] = "reject"


class InstallationSettings(StrictModel):
    max_files: PositiveInt = 10000
    max_file_bytes: PositiveInt = 8 * 1024 * 1024
    max_package_bytes: PositiveInt = 64 * 1024 * 1024
    max_archive_bytes: PositiveInt = 64 * 1024 * 1024
    source_timeout_seconds: PositiveInt = 120
    install_timeout_seconds: PositiveInt = 600
    plan_ttl_seconds: PositiveInt = 1800


class PackageRequirement(StrictModel):
    name: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._-]*$")]
    version: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9.!+_-]*$")]
    sha256: list[Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]] = Field(min_length=1)


class PluginRequirements(StrictModel):
    python: Literal["3.12"] = "3.12"
    packages: list[PackageRequirement] = Field(default_factory=list)
    index_url: str = "https://pypi.org/simple"

    _index = field_validator("index_url")(http_api_url)


class PluginComponents(StrictModel):
    skills: list[NonemptyString] = Field(default_factory=list)
    mcp: list[NonemptyString] = Field(default_factory=list)
    workflows: list[NonemptyString] = Field(default_factory=list)


class PluginManifest(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    name: SkillName
    version: Annotated[
        str, Field(pattern=r"^\d+\.\d+\.\d+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")
    ]
    description: str = ""
    components: PluginComponents
    requirements: PluginRequirements = Field(default_factory=PluginRequirements)
    permissions: list[NonemptyString] = Field(default_factory=list)


class InstallationPlan(Resource):
    kind: Literal["skill", "plugin"]
    source_ref: SourceReference
    digest: Digest
    write_scope: WriteScope
    components: list[ResourceSource]
    dependencies: list[str]
    permissions: list[str]
    approval_ids: list[str] = Field(default_factory=list)
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    expires_at: datetime
    status: Literal[
        "ready", "awaiting_approval", "approved", "executing", "completed", "failed", "expired"
    ]
    job_id: str | None = None
    archive_artifact_id: str | None = None


class InstallationExecute(StrictModel):
    plan_digest: Digest
    expected_version: PositiveInt


class Plugin(Resource):
    name: str
    package_version: str
    package_digest: Digest
    source: ResourceSource
    enabled: StrictBool
    environment_id: str | None = None
    components: list[ResourceSource]
    status: Literal["installed", "disabled", "unavailable"]
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class PluginPatch(StrictModel):
    enabled: StrictBool


class PluginPage(Page[Plugin]):
    pass
