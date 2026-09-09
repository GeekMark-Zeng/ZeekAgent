"""Validate package metadata and every declared component before planning installation."""

import json
import re
from typing import Literal

import yaml
from pydantic import Field, JsonValue, ValidationError

from zeekagent.application.workflow_conversion import check_tree_budget, parse_yaml
from zeekagent.application.workflow_validation import validate_local
from zeekagent.configuration.files import UniqueSafeLoader
from zeekagent.configuration.mcp_files import parse_mcp
from zeekagent.configuration.skill_files import parse_skill
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.installations import InstallationSettings, PluginManifest, PluginRequirements
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.serialization import content_digest
from zeekagent.integrations.package_files import PackageFiles, package_path
from zeekagent.persistence.blobs import content_digest as bytes_digest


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


def unwrap(files: dict[str, bytes], kind: Literal["skill", "plugin"]) -> dict[str, bytes]:
    entrypoints = {"SKILL.md"} if kind == "skill" else {"plugin.json", "plugin.yaml"}
    if entrypoints.intersection(files):
        return files
    first = {path.partition("/")[0] for path in files}
    if len(first) == 1 and all("/" in path for path in files):
        return {path.partition("/")[2]: value for path, value in files.items()}
    return files


def parse_package(
    files: dict[str, bytes],
    kind: Literal["skill", "plugin"],
    limits: InstallationSettings,
    *,
    executable_paths: set[str] | None = None,
) -> tuple[PackageDefinition, dict[str, bytes]]:
    bounded = PackageFiles(limits)
    for path, value in files.items():
        bounded.add(path, value)
    normalized = unwrap(bounded.files, kind)
    executable_paths = (
        {path.partition("/")[2] for path in (executable_paths or set())}
        if normalized is not bounded.files
        else (executable_paths or set())
    )
    files = normalized
    if not files:
        raise ServiceError(ErrorCode.INVALID_REQUEST, "The package is empty.", 422)
    if not executable_paths.issubset(files):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "Executable paths must identify package files.", 422
        )
    digest = content_digest(
        {
            path: {"digest": bytes_digest(data), "executable": path in executable_paths}
            for path, data in sorted(files.items())
        }
    )

    def skill(directory: str) -> PackageComponent:
        path = directory + "/SKILL.md" if directory else "SKILL.md"
        if path not in files:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "A declared skill is missing SKILL.md.", 422
            )
        parsed = parse_skill(
            files[path],
            directory_name=directory.rsplit("/", 1)[-1] if directory else None,
            strict=True,
        )
        prefix = directory + "/" if directory else ""
        resources = [
            name.removeprefix(prefix)
            for name in sorted(files)
            if name.startswith(prefix) and name != path
        ]
        return PackageComponent(
            kind="skill",
            name=parsed.definition.name,
            path=path,
            definition=parsed.definition.model_dump(mode="json"),
            resource_paths=resources,
            diagnostics=parsed.diagnostics,
        )

    if kind == "skill":
        component = skill("")
        return PackageDefinition(
            kind="skill",
            name=component.name,
            version="0.0.0",
            description=str(component.definition["description"]),
            digest=digest,
            components=[component],
            executable_paths=sorted(executable_paths),
        ), files
    manifests = {"plugin.json", "plugin.yaml"}.intersection(files)
    if len(manifests) != 1:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "A plugin requires exactly one plugin.json or plugin.yaml manifest.",
            422,
        )
    try:
        raw = yaml.load(files[next(iter(manifests))].decode("utf-8-sig"), Loader=UniqueSafeLoader)
        check_tree_budget(raw, 32, limits.max_files * 10)
        json.dumps(raw, allow_nan=False)
        manifest = PluginManifest.model_validate(raw)
    except (
        ValueError,
        TypeError,
        UnicodeError,
        RecursionError,
        yaml.YAMLError,
        ValidationError,
    ) as error:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "The plugin manifest is invalid.", 422
        ) from error
    names = [re.sub(r"[-_.]+", "-", item.name).lower() for item in manifest.requirements.packages]
    if len(set(names)) != len(names):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "Dependency names must be unique after normalization.", 422
        )
    components = []
    paths = []
    for directory in manifest.components.skills:
        package_path(directory)
        components.append(skill(directory))
        paths.append(directory)
    for path in manifest.components.mcp:
        package_path(path)
        if path not in files:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "A declared MCP configuration is missing.", 422
            )
        document = parse_mcp(files[path])
        if any(item.severity == "warning" for item in document.diagnostics):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "New MCP packages must declare transport and execution mode explicitly.",
                422,
            )
        for name, entry in document.entries.items():
            if entry.id is not None:
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST,
                    "Package MCP identities are assigned by the service.",
                    422,
                )
            components.append(
                PackageComponent(
                    kind="mcp", name=name, path=path, definition=entry.model_dump(mode="json")
                )
            )
        paths.append(path)
    for path in manifest.components.workflows:
        package_path(path)
        if path not in files:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "A declared workflow is missing.", 422)
        workflow = parse_yaml(
            files[path].decode("utf-8-sig"), limits.max_file_bytes, 64, limits.max_files * 10
        )
        validate_local(workflow, 64, limits.max_files * 10)
        components.append(
            PackageComponent(
                kind="workflow",
                name=workflow.id,
                path=path,
                definition=workflow.model_dump(mode="json", by_alias=True),
            )
        )
        paths.append(path)
    identities = [(item.kind, item.name) for item in components]
    if not components or len(set(identities)) != len(identities) or len(set(paths)) != len(paths):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "Plugin components must be nonempty and uniquely named within their kinds.",
            422,
        )
    return PackageDefinition(
        kind="plugin",
        name=manifest.name,
        version=manifest.version,
        description=manifest.description,
        digest=digest,
        components=components,
        requirements=manifest.requirements,
        permissions=manifest.permissions,
        executable_paths=sorted(executable_paths),
    ), files
