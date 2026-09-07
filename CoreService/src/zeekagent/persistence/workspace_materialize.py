"""Materialize verified contents into a fresh service-owned attempt directory."""

import os
from pathlib import Path

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.persistence.file_snapshots import SnapshotContentStore
from zeekagent.persistence.workspace_git import CaptureControl, Repository, git


def materialize(
    source: Path,
    target: Path,
    owned_root: Path,
    reference: SnapshotBlob,
    repository: Repository,
    store: SnapshotContentStore,
    control: CaptureControl,
    source_identity: dict[str, int] | None = None,
) -> None:
    control.check()
    if (
        not target.is_absolute()
        or target == owned_root
        or not target.resolve().is_relative_to(owned_root.resolve())
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The copy target is outside managed storage.", 403
        )
    for parent in (target, *target.parents):
        if parent.is_symlink() or parent.is_junction():
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Copy storage cannot traverse links.", 403
            )
        if parent == owned_root:
            break
    if target.exists():
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The copy attempt directory already exists.", 409
        )
    manifest = store.verify(reference)
    target.parent.mkdir(parents=True, exist_ok=True)
    if repository.kind == "worktree":
        if source_identity is not None:
            observed = source.lstat()
            if (
                source.is_symlink()
                or source.is_junction()
                or observed.st_dev != source_identity["device"]
                or observed.st_ino != source_identity["inode"]
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The Git workspace root identity changed.", 409
                )
        assert repository.head is not None
        git(
            source,
            ["worktree", "add", "--detach", "--no-checkout", str(target), repository.head],
            control,
        )
        git(target, ["read-tree", repository.head], control)
    else:
        target.mkdir()
    for path in manifest.directories:
        control.check()
        (target / path).mkdir(parents=True, exist_ok=True)
    for entry in manifest.files:
        control.check()
        destination = target / entry.path
        # This tree is private and fresh. Exclusive creation detects host filename collisions.
        if not destination.resolve().is_relative_to(target.resolve()):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The manifest path escapes the copy.", 403
            )
        destination.parent.mkdir(parents=True, exist_ok=True)
        data = store.blobs.read(entry.digest, entry.byte_length)
        with destination.open("xb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
        if os.name != "nt":
            destination.chmod(0o755 if entry.executable else 0o644)
    control.check()
