"""Fully capture a settled private command tree without consulting ignore rules or Git."""

import os
import stat

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.working_copies import WorkingCopySettings
from zeekagent.modules.capabilities.files.api.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.api.workspace_capture import (
    CapturedTree,
    StableCapture,
    identity,
)
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl, Repository
from zeekagent.modules.contracts.api.snapshots import SnapshotWriter


def _inventory(
    files: ReadOnlyFiles, settings: WorkingCopySettings, control: CaptureControl
) -> dict[str, tuple[int, ...]]:
    observed = {"": identity(files.target(".").lstat())}
    pending = ["."]
    aliases: set[str] = set()
    file_count = 0
    total = 0
    while pending:
        directory = pending.pop()
        control.check()
        for path, kind in files.entries(directory, control, include_reserved=True):
            if kind not in {"file", "directory"}:
                StableCapture.unsupported(
                    path,
                    "Private command output cannot contain Git metadata, links, or special files.",
                )
            if len(observed) >= files.max_entries or len(path.split("/")) > 64:
                StableCapture.capacity(path)
            key = os.path.normcase(path)
            if key in aliases:
                StableCapture.unsupported(path, "Private command output contains file aliases.")
            aliases.add(key)
            target = files.target(path)
            info = target.lstat()
            if kind == "directory":
                if not stat.S_ISDIR(info.st_mode):
                    raise FileNotFoundError("The private directory changed during capture.")
                pending.append(path)
            else:
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    StableCapture.unsupported(
                        path, "Private command files must be regular without hard links."
                    )
                file_count += 1
                total += info.st_size
                if (
                    file_count > settings.max_files
                    or info.st_size > settings.max_file_bytes
                    or total > settings.max_total_bytes
                ):
                    StableCapture.capacity(path)
            observed[path] = identity(info)
    return observed


def capture_command_output(
    store: SnapshotWriter,
    settings: WorkingCopySettings,
    control: CaptureControl,
    files: ReadOnlyFiles,
) -> CapturedTree:
    """Freeze every private file, including new ignored paths, after its process settles.

    Reading repository metadata or parsing generated ignore files would permit a
    command to hide undeclared output. This traversal deliberately does neither.
    Two bounded inventories and guarded reads reject changes during observation.
    """
    files.target(".")
    reader = ReadOnlyFiles(
        files.root, max_file_bytes=settings.max_file_bytes, max_entries=files.max_entries
    )
    if reader.root_identity != files.root_identity:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The private command root changed.", 409)
    for _ in range(settings.capture_attempts):
        try:
            initial = _inventory(reader, settings, control)
            entries = []
            directories = []
            for path, observed in sorted(initial.items()):
                control.check()
                if not path:
                    continue
                if stat.S_ISDIR(observed[2]):
                    directories.append(path)
                    continue
                if identity(reader.target(path).lstat()) != observed:
                    raise FileNotFoundError("The private file changed before capture.")
                data = reader.bytes(path, control)
                if identity(reader.target(path).lstat()) != observed:
                    raise FileNotFoundError("The private file changed after capture.")
                entries.append(store.put_file(path, data, executable=bool(observed[2] & 0o111)))
            if initial == _inventory(reader, settings, control):
                return CapturedTree(
                    store.publish(entries, directories=directories),
                    Repository("snapshot"),
                    utc_now(),
                )
        except FileNotFoundError:
            continue
    raise ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        "The private command output kept changing after process completion.",
        409,
    )
