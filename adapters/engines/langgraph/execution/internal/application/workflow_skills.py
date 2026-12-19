"""Capture exact skill content and assets for immutable executable workflow versions."""

from pathlib import Path

from zeekagent.adapters.engines.langgraph.execution.internal.application.working_copies import (
    owned_thread,
)
from zeekagent.adapters.filesystem.api.atomic_file import bytes_digest
from zeekagent.adapters.filesystem.api.package_files import read_directory
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.skills import FrozenSkill, Skill


async def freeze_skill(
    skill: Skill, artifacts: ArtifactService, settings: AppSettings
) -> FrozenSkill:
    if not skill.source.path:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The skill source has no readable directory.", 503
        )
    root = Path(skill.source.path).parent
    control = CaptureControl(settings.installations.source_timeout_seconds)

    def capture() -> FrozenSkill:
        files = read_directory(root, settings.installations, control)
        if (
            "SKILL.md" not in files
            or bytes_digest(files["SKILL.md"]) != skill.source.digest
            or set(files) - {"SKILL.md"} != set(skill.resource_paths)
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The skill changed during workflow preparation.", 409
            )
        resources = {
            path: SnapshotBlob(digest=artifacts.blobs.put(data), byte_length=len(data))
            for path, data in files.items()
            if path != "SKILL.md"
        }
        if read_directory(root, settings.installations, control) != files:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The skill assets changed during capture.", 409
            )
        return FrozenSkill(skill=skill, resources=resources)

    return await owned_thread(capture, control)
