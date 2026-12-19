"""Optimistic atomic writes for bounded YAML resources under explicit source roots."""

import hashlib
import os
import stat
import tempfile
from pathlib import Path, PurePosixPath

from filelock import FileLock, Timeout

from zeekagent.adapters.filesystem.internal.configuration.atomic_file import (
    MAX_CONFIG_BYTES,
    bytes_digest,
    checked_root,
    conflict,
    read_bytes,
)
from zeekagent.domain.errors import ErrorCode, ServiceError


def resource_path(root: Path, relative: str) -> Path:
    checked_root(root)
    value = PurePosixPath(relative)
    if (
        value.is_absolute()
        or not value.parts
        or any(part in {".", ".."} or ":" in part or "\\" in part for part in value.parts)
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The resource path is outside its source root.", 403
        )
    current = root
    for part in value.parts:
        current = current / part
        if current.is_symlink() or current.is_junction():
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Resource paths cannot traverse links.", 403
            )
    # checked_root already required this exact absolute path to be canonical.
    if not current.resolve().is_relative_to(root.absolute()):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The resource path escaped its source root.", 403
        )
    return current


def replace_resource_file(
    root: Path, relative: str, expected_digest: str, content: bytes | None, lock_directory: Path
) -> None:
    path = resource_path(root, relative)
    if content is not None and len(content) > MAX_CONFIG_BYTES:
        raise ServiceError(
            ErrorCode.PAYLOAD_TOO_LARGE, "The resource definition is too large.", 413
        )
    lock_directory.mkdir(parents=True, exist_ok=True)
    lock_id = hashlib.sha256(os.path.normcase(str(path.absolute())).encode()).hexdigest()
    temporary = None
    try:
        with FileLock(str(lock_directory / (lock_id + ".lock")), timeout=5):
            path = resource_path(root, relative)
            current = bytes_digest(read_bytes(path))
            if current == bytes_digest(content):
                return
            if current != expected_digest:
                raise conflict()
            if not root.is_dir():
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "The resource root is missing.", 404
                )
            if content is None:
                path.unlink()
            else:
                path.parent.mkdir(parents=True, exist_ok=True)
                resource_path(root, relative)
                descriptor, name = tempfile.mkstemp(
                    prefix=".resource-", suffix=".tmp", dir=path.parent
                )
                temporary = Path(name)
                with os.fdopen(descriptor, "wb") as stream:
                    stream.write(content)
                    stream.flush()
                    os.fsync(stream.fileno())
                if path.exists():
                    os.chmod(temporary, stat.S_IMODE(path.stat().st_mode))
                if bytes_digest(read_bytes(resource_path(root, relative))) != current:
                    raise conflict()
                os.replace(temporary, resource_path(root, relative))
                temporary = None
            if os.name != "nt":
                directory = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
    except Timeout:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "The resource source is being written.", 503
        ) from None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
