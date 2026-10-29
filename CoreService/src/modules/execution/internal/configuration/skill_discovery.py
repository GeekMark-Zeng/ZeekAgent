"""Discover bounded layered skill roots without executing scripts or following links."""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import sha256_hex
from zeekagent.modules.capabilities.files.api.skill_files import (
    ParsedSkill,
    read_skill,
    skill_resources,
)

SkillScope = Literal[
    "builtin", "user_common", "user_zeek", "workspace_common", "workspace_zeek", "plugin"
]
PRIORITY = {
    "builtin": 0,
    "user_common": 2,
    "user_zeek": 3,
    "workspace_common": 4,
    "workspace_zeek": 5,
    "plugin": 0,
}


@dataclass(frozen=True)
class SkillRoot:
    path: Path
    scope: SkillScope
    workspace_id: str | None = None
    plugin_namespace: str | None = None

    def __post_init__(self) -> None:
        if (self.scope == "plugin") != bool(self.plugin_namespace):
            raise ValueError("Plugin skills require their own namespace.")
        if self.scope.startswith("workspace_") and self.workspace_id is None:
            raise ValueError("Workspace skill roots require a workspace identity.")


@dataclass(frozen=True)
class DiscoveredSkill:
    root: SkillRoot
    directory: Path
    parsed: ParsedSkill
    resource_paths: list[str]

    @property
    def id(self) -> str:
        return (
            "skill_"
            + sha256_hex(
                {
                    "scope": self.root.scope,
                    "root": "builtin"
                    if self.root.scope == "builtin"
                    else str(self.root.path.absolute()),
                    "workspace_id": self.root.workspace_id,
                    "plugin": self.root.plugin_namespace,
                    "directory": self.directory.name,
                }
            )[:32]
        )

    @property
    def qualified_name(self) -> str:
        name = self.parsed.definition.name
        if self.root.plugin_namespace:
            return self.root.plugin_namespace + "/" + name
        if self.root.scope == "builtin":
            return "builtin:" + name
        return (
            f"workspace:{self.root.workspace_id}:" if self.root.workspace_id else "user:"
        ) + name


@dataclass(frozen=True)
class UnavailableSkill:
    root: SkillRoot
    directory: Path


@dataclass
class SkillDiscovery:
    skills: list[DiscoveredSkill] = field(default_factory=list)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    unavailable: list[UnavailableSkill] = field(default_factory=list)
    complete: bool = True


def skill_roots(
    home: Path,
    data: Path,
    workspace: Path | None = None,
    workspace_id: str | None = None,
    builtin: Path | None = None,
) -> list[SkillRoot]:
    result = [SkillRoot(builtin, "builtin")] if builtin else []
    result.extend(
        [
            SkillRoot(home / ".agents" / "skills", "user_common"),
            SkillRoot(data / "skills", "user_zeek"),
        ]
    )
    if workspace is not None:
        result.extend(
            [
                SkillRoot(workspace / ".agents" / "skills", "workspace_common", workspace_id),
                SkillRoot(workspace / ".zeek" / "skills", "workspace_zeek", workspace_id),
            ]
        )
    return result


def discover_skills(
    roots: list[SkillRoot],
    *,
    max_entries: int = 10000,
    max_definition_bytes: int = 16 * 1024 * 1024,
) -> SkillDiscovery:
    if min(max_entries, max_definition_bytes) < 1:
        raise ValueError("Skill discovery requires a positive entry budget.")
    discovery = SkillDiscovery()
    scanned = 0
    definition_bytes = 0

    def count_entry() -> None:
        nonlocal scanned
        scanned += 1
        if scanned > max_entries:
            raise ServiceError(
                ErrorCode.PAYLOAD_TOO_LARGE, "The skill catalog exceeds its discovery budget.", 413
            )

    for root in roots:
        try:
            if not root.path.exists():
                continue
            if root.path.absolute() != root.path.resolve() or root.path.is_junction():
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "Skill roots cannot traverse links.", 403
                )
            with os.scandir(root.path) as entries:
                children = []
                for entry in entries:
                    scanned += 1
                    if scanned > max_entries:
                        raise ServiceError(
                            ErrorCode.PAYLOAD_TOO_LARGE,
                            "The skill catalog exceeds its discovery budget.",
                            413,
                        )
                    children.append(Path(entry.path))
            for directory in sorted(children):
                if directory.name.startswith(".") or not directory.is_dir():
                    continue
                try:
                    if not (directory / "SKILL.md").exists():
                        continue
                    parsed = read_skill(directory, allow_shared_inodes=root.scope == "builtin")
                    definition_bytes += parsed.byte_length
                    if definition_bytes > max_definition_bytes:
                        raise ServiceError(
                            ErrorCode.PAYLOAD_TOO_LARGE,
                            "The skill catalog exceeds its definition byte budget.",
                            413,
                        )
                    discovery.skills.append(
                        DiscoveredSkill(
                            root,
                            directory,
                            parsed,
                            skill_resources(
                                directory,
                                max_files=max_entries,
                                on_entry=count_entry,
                                allow_shared_inodes=root.scope == "builtin",
                            ),
                        )
                    )
                except (OSError, ServiceError) as error:
                    discovery.unavailable.append(UnavailableSkill(root, directory))
                    discovery.diagnostics.append(
                        Diagnostic(
                            code="invalid_skill_source",
                            severity="warning",
                            path=str(directory),
                            message=error.message
                            if isinstance(error, ServiceError)
                            else "The skill source is unavailable.",
                        )
                    )
                    if scanned > max_entries or definition_bytes > max_definition_bytes:
                        discovery.complete = False
                        return discovery
        except (OSError, ServiceError) as error:
            discovery.complete = False
            discovery.diagnostics.append(
                Diagnostic(
                    code="skill_discovery_unavailable",
                    severity="warning",
                    path=str(root.path),
                    message=error.message
                    if isinstance(error, ServiceError)
                    else "The skill root is unavailable.",
                )
            )
            if scanned > max_entries:
                break
    return discovery


def effective_skills(skills: list[DiscoveredSkill]) -> list[DiscoveredSkill]:
    groups: dict[tuple[str | None, str], list[DiscoveredSkill]] = {}
    for skill in skills:
        groups.setdefault((skill.root.plugin_namespace, skill.parsed.definition.name), []).append(
            skill
        )
    result: list[DiscoveredSkill] = []
    for candidates in groups.values():
        priority = max(PRIORITY[item.root.scope] for item in candidates)
        result.extend(item for item in candidates if PRIORITY[item.root.scope] == priority)
    return sorted(result, key=lambda item: (item.qualified_name, item.id))


def resolve_skill(skills: list[DiscoveredSkill], reference: str) -> DiscoveredSkill:
    direct = [item for item in skills if item.id == reference]
    if len(direct) == 1:
        return direct[0]
    effective = effective_skills(skills)
    qualified = effective_skills([item for item in skills if item.qualified_name == reference])
    candidates = qualified or [
        item for item in effective if item.parsed.definition.name == reference
    ]
    if len(candidates) != 1:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT if candidates else ErrorCode.RESOURCE_NOT_FOUND,
            "Use an unambiguous skill resource or namespace reference."
            if candidates
            else "Skill not found.",
            409 if candidates else 404,
        )
    return candidates[0]
