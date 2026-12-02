"""Inspect the one user-designated directory and create at most one child of its verified parent."""

import os
import stat
import sys
from pathlib import Path

from zeekagent.domain.hyper_workspace_registration import (
    DirectorySnapshot,
    changed,
    directory_error,
    observe_directory,
)


def identity(info: os.stat_result) -> tuple[int, int]:
    return info.st_dev, info.st_ino


def inspect_directory(
    requested: Path, storage: Path, *, allow_missing: bool, base: Path | None = None
) -> DirectorySnapshot:
    if (
        not requested.is_absolute()
        or ".." in requested.parts
        or (
            os.name == "nt"
            and (
                str(requested).startswith(("\\\\.\\", "\\\\?\\GLOBALROOT"))
                or any(Path(part).is_reserved() or ":" in part for part in requested.parts[1:])
            )
        )
    ):
        raise directory_error(
            "invalid_root", "Choose a workspace directory by its local path.", 422
        )
    try:
        parent = requested.parent.resolve(strict=True)
        parent_stat = parent.stat()
        path = requested.resolve(strict=False)
        private = storage.resolve(strict=True)
        if path.is_relative_to(private) or private.is_relative_to(path):
            raise directory_error(
                "service_storage", "Choose a directory outside private service storage.", 403
            )
        if base is not None and not path.is_relative_to(base.resolve(strict=True)):
            raise directory_error(
                "outside_base", "The resolved directory is outside the specified base.", 403
            )
        try:
            info = path.stat()
        except FileNotFoundError as error:
            if not allow_missing or requested.is_symlink() or requested.is_junction():
                raise directory_error(
                    "directory_missing", "The requested workspace directory does not exist.", 422
                ) from error
            recorded = None
        else:
            if not stat.S_ISDIR(info.st_mode):
                raise directory_error(
                    "not_directory", "The requested workspace path is a file.", 422
                )
            with os.scandir(path):
                pass
            recorded = identity(info)
        return DirectorySnapshot(
            requested=str(requested),
            canonical=str(path),
            parent=str(parent),
            parent_identity=identity(parent_stat),
            identity=recorded,
        )
    except (FileNotFoundError, NotADirectoryError) as error:
        raise directory_error(
            "parent_missing", "The parent workspace directory does not exist.", 422
        ) from error
    except (OSError, RuntimeError, ValueError) as error:
        raise directory_error(
            "directory_inaccessible", "The workspace directory is inaccessible.", 403
        ) from error


def create_empty_child(binding: DirectorySnapshot) -> tuple[bool, tuple[int, int]]:
    parent, leaf = Path(binding.parent), Path(binding.canonical).name
    if not leaf or Path(binding.canonical).parent != parent:
        raise changed()
    if sys.platform == "win32":
        from zeekagent.modules.capabilities.files.internal.integrations.windows_directory import (
            create_child,
        )

        return create_child(parent, leaf, binding.parent_identity)
    descriptor = os.open(parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        if identity(os.fstat(descriptor)) != binding.parent_identity:
            raise changed()
        try:
            os.mkdir(leaf, mode=0o700, dir_fd=descriptor)
            created = True
        except FileExistsError:
            created = False
        with observe_directory(created):
            info = os.stat(leaf, dir_fd=descriptor, follow_symlinks=False)
            if not stat.S_ISDIR(info.st_mode):
                raise changed()
            return created, identity(info)
    finally:
        os.close(descriptor)
