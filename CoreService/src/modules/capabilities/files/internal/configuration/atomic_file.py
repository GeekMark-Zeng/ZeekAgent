"""Bounded configuration revisions and atomic replacement with optimistic conflict checks."""

import hashlib
import os
import stat
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path

import yaml
from filelock import FileLock, Timeout

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.files.internal.configuration.files import (
    ConfigurationDocument,
    configuration_path,
    parse_document,
)

MAX_CONFIG_BYTES = 4 * 1024 * 1024


@dataclass(frozen=True)
class ConfigurationRevision:
    root: Path
    workspace: bool
    digest: str
    document: ConfigurationDocument


def bytes_digest(content: bytes | None) -> str:
    return "missing" if content is None else "sha256:" + hashlib.sha256(content).hexdigest()


def read_bytes(path: Path) -> bytes | None:
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "Configuration must be a file.", 403)
        with path.open("rb") as stream:
            if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "Configuration must be a file.", 403
                )
            content = stream.read(MAX_CONFIG_BYTES + 1)
        if len(content) > MAX_CONFIG_BYTES:
            raise ServiceError(ErrorCode.PAYLOAD_TOO_LARGE, "The configuration is too large.", 413)
        return content
    except FileNotFoundError:
        return None


def conflict() -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "The source configuration changed. Read its current version before saving.",
        409,
    )


def read_revision(root: Path, *, workspace: bool) -> ConfigurationRevision:
    root = root.absolute()
    checked_root(root)
    path = configuration_path(root, workspace=workspace)
    content = read_bytes(path)
    document = ConfigurationDocument() if content is None else parse_document(content, path)
    if read_bytes(configuration_path(root, workspace=workspace)) != content:
        raise conflict()
    return ConfigurationRevision(root, workspace, bytes_digest(content), document)


def serialize_document(document: ConfigurationDocument) -> bytes:
    validated = ConfigurationDocument.model_validate(document.model_dump(mode="json"))
    content = yaml.safe_dump(
        validated.model_dump(mode="json"), allow_unicode=False, sort_keys=False
    ).encode("utf-8")
    if len(content) > MAX_CONFIG_BYTES:
        raise ServiceError(ErrorCode.PAYLOAD_TOO_LARGE, "The configuration is too large.", 413)
    return content


def checked_root(root: Path) -> None:
    if root.absolute() != root.resolve():
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The configuration root traverses a link.", 403
        )


def _retry_file_sharing(operation: Callable[[], None]) -> None:
    for delay in (0, 0.01, 0.02, 0.04, 0.08, 0.16):
        if delay:
            time.sleep(delay)
        try:
            operation()
            return
        except OSError as error:
            if getattr(error, "winerror", None) not in (32, 33):
                raise
    raise ServiceError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "The configuration file is in use. Retry the same save.",
        503,
        retryable=True,
    )


def replace_configuration(
    root: Path,
    *,
    workspace: bool,
    expected_digest: str,
    content: bytes,
    lock_directory: Path,
) -> None:
    checked_root(root)
    path = configuration_path(root, workspace=workspace)
    identity = hashlib.sha256(os.path.normcase(str(path.absolute())).encode()).hexdigest()
    lock_directory.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with FileLock(str(lock_directory / (identity + ".lock")), timeout=5):
            checked_root(root)
            path = configuration_path(root, workspace=workspace)
            current = bytes_digest(read_bytes(path))
            if current == bytes_digest(content):
                return
            if current != expected_digest:
                raise conflict()
            if not root.is_dir():
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "Configuration root is missing.", 404
                )
            path.parent.mkdir(exist_ok=True)
            configuration_path(root, workspace=workspace)
            descriptor, name = tempfile.mkstemp(prefix=".config-", suffix=".tmp", dir=path.parent)
            stage = temporary = Path(name)
            with os.fdopen(descriptor, "wb") as stream:
                stream.write(content)
                stream.flush()
                os.fsync(stream.fileno())

            # Short-lived Windows readers can hold the staging file across the rename.
            # Revalidate scope, contents and access mode on every attempt under the writer lock.
            def publish() -> None:
                checked_root(root)
                destination = configuration_path(root, workspace=workspace)
                if bytes_digest(read_bytes(destination)) != current:
                    raise conflict()
                if destination.exists():
                    os.chmod(stage, stat.S_IMODE(destination.stat().st_mode))
                checked_root(root)
                os.replace(stage, destination)

            _retry_file_sharing(publish)
            temporary = None
            if os.name != "nt":
                directory = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                try:
                    os.fsync(directory)
                finally:
                    os.close(directory)
    except Timeout:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE, "Configuration is being written by another task.", 503
        ) from None
    finally:
        if temporary is not None:
            _retry_file_sharing(partial(temporary.unlink, missing_ok=True))
