"""Guarded single-item filesystem effects; no recursive deletion or Git writes."""

import errno
import os
import stat
import tempfile
from pathlib import Path

from zeekagent.domain.changes import ChangeFile, FileState
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import validate_snapshot_path
from zeekagent.modules.capabilities.files.internal.persistence.workspace_capture import identity
from zeekagent.modules.capabilities.files.internal.persistence.workspace_git import CaptureControl
from zeekagent.modules.contracts.api.blob_identity import content_digest
from zeekagent.modules.contracts.api.snapshots import BlobReader


def conflict(path: str) -> ServiceError:
    return ServiceError(
        ErrorCode.MERGE_CONFLICT,
        "The target no longer matches the reviewed state.",
        409,
        details={"path": path},
    )


def check_root(root: Path, expected: dict[str, int]) -> None:
    value = root.lstat()
    if (
        root.is_symlink()
        or root.is_junction()
        or not stat.S_ISDIR(value.st_mode)
        or value.st_dev != expected["device"]
        or value.st_ino != expected["inode"]
    ):
        raise conflict("")


def safe_target(root: Path, path: str) -> Path:
    validate_snapshot_path(path)
    target = root / path
    for parent in (target, *target.parents):
        if parent.is_symlink() or parent.is_junction():
            raise conflict(path)
        if parent == root:
            break
    if not target.resolve().is_relative_to(root.resolve()):
        raise conflict(path)
    return target


def observe(root: Path, path: str, max_bytes: int) -> FileState | None:
    target = safe_target(root, path)
    try:
        prior = target.lstat()
    except OSError as error:
        if error.errno in {errno.ENOENT, errno.ENOTDIR}:
            return None
        raise
    if stat.S_ISDIR(prior.st_mode):
        return FileState(kind="directory")
    if not stat.S_ISREG(prior.st_mode) or prior.st_size > max_bytes:
        raise conflict(path)
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    with os.fdopen(os.open(target, flags), "rb") as source:
        before = identity(os.fstat(source.fileno()))[:5]
        if before != identity(prior)[:5]:
            raise conflict(path)
        data = source.read(prior.st_size + 1)
        if identity(os.fstat(source.fileno()))[:5] != before or len(data) != prior.st_size:
            raise conflict(path)
    if identity(target.lstat()) != identity(prior):
        raise conflict(path)
    return FileState(
        kind="file",
        digest=content_digest(data),
        byte_length=len(data),
        executable=bool(prior.st_mode & 0o111),
    )


def check_item(root: Path, item: ChangeFile, max_bytes: int) -> None:
    if observe(root, item.old_path or item.path, max_bytes) != item.before_state:
        raise conflict(item.old_path or item.path)
    if item.old_path and observe(root, item.path, max_bytes) is not None:
        raise conflict(item.path)


def preflight(root: Path, files: list[ChangeFile], max_bytes: int) -> set[str]:
    conflicts: set[str] = set()
    created_directories = {
        item.path for item in files if item.after_state and item.after_state.kind == "directory"
    }
    removals = {
        item.old_path or item.path
        for item in files
        if item.old_path
        or item.after_state is None
        or (item.before_state and item.before_state.kind != item.after_state.kind)
    }
    for item in files:
        try:
            check_item(root, item, max_bytes)
            if item.after_state is not None:
                parts = item.path.split("/")
                for index in range(1, len(parts)):
                    parent = "/".join(parts[:index])
                    if parent not in created_directories and observe(
                        root, parent, max_bytes
                    ) != FileState(kind="directory"):
                        raise conflict(parent)
            if (
                item.before_state
                and item.before_state.kind == "directory"
                and item.path in removals
            ):
                with os.scandir(safe_target(root, item.path)) as children:
                    if any(item.path + "/" + child.name not in removals for child in children):
                        raise conflict(item.path)
        except (ServiceError, OSError, ValueError):
            conflicts.add(item.id)
    return conflicts


def ordered_items(files: list[ChangeFile]) -> list[ChangeFile]:
    pending = {item.id: item for item in files}
    ordered: list[ChangeFile] = []
    while pending:
        ready = sorted(
            (
                item
                for item in pending.values()
                if not set(item.dependency_file_ids) & pending.keys()
            ),
            key=lambda item: item.path,
        )
        if not ready:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The selected tree changes form a cycle.", 409
            )
        for item in ready:
            ordered.append(item)
            del pending[item.id]
    return ordered


def write_file(
    root: Path, item: ChangeFile, store: BlobReader, control: CaptureControl, *, replace: bool
) -> None:
    state = item.after_state
    assert state and state.digest is not None and state.byte_length is not None
    data = store.read(state.digest, state.byte_length)
    target = safe_target(root, item.path)
    mode = stat.S_IMODE(target.stat().st_mode) if replace else 0o644
    if not state.executable:
        mode &= ~0o111
    elif not mode & 0o111:
        mode |= 0o111
    descriptor, temporary = tempfile.mkstemp(prefix=".zeek-apply-", dir=target.parent)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        if os.name != "nt":
            Path(temporary).chmod(mode)
        control.check()
        if replace:
            check_item(root, item, store.max_bytes)
            os.replace(temporary, target)
        else:
            # Hard-link publication is exclusive and does not replace a newly appeared file.
            os.link(temporary, target)
    finally:
        Path(temporary).unlink(missing_ok=True)


def apply_item(
    root: Path,
    root_identity: dict[str, int],
    item: ChangeFile,
    store: BlobReader,
    control: CaptureControl,
) -> None:
    control.check()
    check_root(root, root_identity)
    check_item(root, item, store.max_bytes)
    source = safe_target(root, item.old_path or item.path)
    target = safe_target(root, item.path)
    before, after = item.before_state, item.after_state
    if item.old_path:
        write_file(root, item, store, control, replace=False)
        if observe(root, item.old_path, store.max_bytes) != before:
            raise conflict(item.old_path)
        source.unlink()
    elif after is None:
        source.rmdir() if before and before.kind == "directory" else source.unlink()
    elif after.kind == "directory":
        if before and before.kind == "file":
            source.unlink()
        target.mkdir()
    else:
        if before and before.kind == "directory":
            source.rmdir()
        write_file(root, item, store, control, replace=before is not None and before.kind == "file")
    control.check()
    if observe(root, item.path, store.max_bytes) != after:
        raise conflict(item.path)
    if item.old_path and observe(root, item.old_path, store.max_bytes) is not None:
        raise conflict(item.old_path)
