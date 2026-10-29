"""Refresh only an unchanged managed index after its committed reference is confirmed."""

import os
from pathlib import Path

from zeekagent.domain.git_operations import GitTarget
from zeekagent.modules.capabilities.files.internal.integrations.git_read_view import metadata_bytes
from zeekagent.modules.contracts.api.blob_identity import content_digest


def refresh_copy_index(target: GitTarget, prepared: bytes) -> bool:
    path = Path(target.git_directory) / "index"
    lock = path.with_name("index.lock")
    current = metadata_bytes(path, 32 * 1024 * 1024)
    if current == prepared:
        return True
    if content_digest(current) != target.index_digest:
        return False
    try:
        descriptor = os.open(lock, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        return False
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(prepared)
            output.flush()
            os.fsync(output.fileno())
        if metadata_bytes(path, 32 * 1024 * 1024) != current:
            return False
        os.replace(lock, path)
        return True
    finally:
        lock.unlink(missing_ok=True)
