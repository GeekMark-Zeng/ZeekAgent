"""Parse standard frontmatter safely and enumerate bounded skill resource trees."""

import json
import os
import shlex
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.skills import SkillDefinition
from zeekagent.modules.capabilities.files.api.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.capabilities.files.internal.configuration.atomic_file import (
    MAX_CONFIG_BYTES,
    bytes_digest,
)
from zeekagent.modules.capabilities.files.internal.configuration.files import UniqueSafeLoader
from zeekagent.modules.capabilities.files.internal.configuration.resource_files import resource_path


@dataclass(frozen=True)
class ParsedSkill:
    definition: SkillDefinition
    diagnostics: list[Diagnostic]
    digest: str
    byte_length: int


def parse_skill(
    data: bytes,
    *,
    directory_name: str | None = None,
) -> ParsedSkill:
    if len(data) > MAX_CONFIG_BYTES:
        raise ServiceError(ErrorCode.PAYLOAD_TOO_LARGE, "The skill definition is too large.", 413)
    diagnostics: list[Diagnostic] = []

    try:
        lines = data.decode("utf-8-sig").splitlines(keepends=True)
        if not lines or lines[0].strip() != "---":
            raise ValueError("A skill requires YAML frontmatter.")
        boundary = next(index for index in range(1, len(lines)) if lines[index].strip() == "---")
        value = yaml.load("".join(lines[1:boundary]), Loader=UniqueSafeLoader)
        if not isinstance(value, dict):
            raise ValueError("Skill frontmatter must be an object.")
        json.dumps(value, allow_nan=False)
        if "allowed-tools" in value:
            if "allowed_tools" in value:
                raise ValueError("The allowed tools field was declared twice.")
            raw_tools = value.pop("allowed-tools")
            if isinstance(raw_tools, str):
                lexer = shlex.shlex(raw_tools, posix=True)
                lexer.whitespace_split, lexer.commenters, lexer.escape = True, "", ""
                value["allowed_tools"] = list(lexer)
            else:
                raise ValueError("The allowed-tools field requires a space-separated string.")
        elif "allowed_tools" in value:
            raise ValueError("Use the standard allowed-tools frontmatter field.")
        if "body" in value:
            raise ValueError("Skill instructions belong after the frontmatter.")
        definition = SkillDefinition.model_validate(
            {**value, "body": "".join(lines[boundary + 1 :])}
        )
        if directory_name is not None and definition.name != directory_name:
            raise ValueError("The skill name must match its directory.")
        if definition.allowed_tools:
            diagnostics.append(
                Diagnostic(
                    code="skill_tools_are_not_grants",
                    severity="info",
                    message="Declared skill tools do not expand agent or service permissions.",
                )
            )
        return ParsedSkill(definition, diagnostics, bytes_digest(data), len(data))
    except (
        UnicodeError,
        ValueError,
        TypeError,
        StopIteration,
        RecursionError,
        yaml.YAMLError,
    ):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "The skill definition is invalid.", 422
        ) from None


def render_skill(definition: SkillDefinition) -> bytes:
    metadata: dict[str, Any] = definition.model_dump(exclude={"body"}, exclude_none=True)
    tools = metadata.pop("allowed_tools", [])
    if tools:
        metadata["allowed-tools"] = " ".join(shlex.quote(tool) for tool in tools)
    return (
        "---\n"
        + yaml.safe_dump(metadata, sort_keys=False, allow_unicode=True)
        + "---\n"
        + definition.body
    ).encode("utf-8")


def read_skill(directory: Path, *, allow_shared_inodes: bool = False) -> ParsedSkill:
    path = resource_path(directory, "SKILL.md")
    if not path.is_file():
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "The directory has no SKILL.md.", 404)
    if not allow_shared_inodes and path.stat().st_nlink != 1:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "Skill definitions cannot share inodes.", 403
        )
    data = ReadOnlyFiles(directory, max_file_bytes=MAX_CONFIG_BYTES).bytes(
        "SKILL.md", CaptureControl(10)
    )
    if not allow_shared_inodes and path.stat().st_nlink != 1:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The skill definition identity changed.", 403
        )
    return parse_skill(
        data,
        directory_name=directory.name,
    )


def skill_resources(
    directory: Path,
    *,
    max_files: int = 10000,
    max_depth: int = 16,
    on_entry: Callable[[], None] | None = None,
    allow_shared_inodes: bool = False,
) -> list[str]:
    if min(max_files, max_depth) < 1:
        raise ValueError("Skill resource limits must be positive.")
    resource_path(directory, "SKILL.md")
    result: list[str] = []
    pending = [(directory, 0)]
    entries = 0
    while pending:
        current, depth = pending.pop()
        with os.scandir(current) as children:
            for entry in children:
                if entry.name == ".git":
                    continue
                entries += 1
                if on_entry is not None:
                    on_entry()
                if entries > max_files:
                    raise ServiceError(
                        ErrorCode.PAYLOAD_TOO_LARGE, "The skill has too many resources.", 413
                    )
                path = resource_path(directory, Path(entry.path).relative_to(directory).as_posix())
                mode = path.lstat().st_mode
                if stat.S_ISDIR(mode):
                    if depth + 1 > max_depth:
                        raise ServiceError(
                            ErrorCode.PAYLOAD_TOO_LARGE, "The skill resource tree is too deep.", 413
                        )
                    pending.append((path, depth + 1))
                elif stat.S_ISREG(mode):
                    if not allow_shared_inodes and path.stat().st_nlink != 1:
                        raise ServiceError(
                            ErrorCode.PERMISSION_DENIED, "Skill resources cannot share inodes.", 403
                        )
                    relative = path.relative_to(directory).as_posix()
                    if relative != "SKILL.md":
                        result.append(relative)
                else:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED, "Skill resources must be regular files.", 403
                    )
    return sorted(result)
