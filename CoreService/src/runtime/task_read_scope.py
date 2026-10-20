"""Restrict actual fixed input trees, including discovery and validation inputs."""

from pathlib import PurePosixPath
from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.task_constraints import ScopeTarget


def scoped_manifest(manifest: FileManifest, targets: list[ScopeTarget] | None) -> FileManifest:
    if targets is None:
        return manifest
    files = tuple(
        entry for entry in manifest.files if any(target.matches(entry.path) for target in targets)
    )
    directories = {
        path
        for path in manifest.directories
        if any(target.kind == "subtree" and target.matches(path) for target in targets)
    }
    for entry in files:
        directories.update(
            parent.as_posix()
            for parent in PurePosixPath(entry.path).parents
            if parent.as_posix() != "."
        )
    return FileManifest(files=files, directories=tuple(sorted(directories)))


def require_task_read(binding: dict[str, Any], name: str, arguments: dict[str, Any]) -> None:
    """Reject direct reads before touching a path outside the frozen input scope."""
    targets = binding.get("read_paths")
    if targets is None or name != "read_file":
        return
    path = arguments.get("path")
    if not isinstance(path, str) or not any(
        ScopeTarget.model_validate(target).matches(path) for target in targets
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "The requested file is outside this task's admitted read scope.",
            403,
            details={"reason": "task_read_scope", "tool": name},
        )
