"""Bounded content-addressed byte storage with atomic publication and integrity checks."""

import hashlib
import os
import re
import tempfile
from pathlib import Path

from zeekagent.domain.errors import ErrorCode, ServiceError


def content_digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


class BlobStore:
    def __init__(self, data_dir: Path, max_bytes: int) -> None:
        self.root = data_dir / "blobs"
        self.max_bytes = max_bytes

    def _path(self, digest: str) -> Path:
        if re.fullmatch(r"sha256:[a-f0-9]{64}", digest) is None:
            raise ValueError("Invalid blob digest.")
        path = self.root / digest[7:]
        if self.root.is_symlink() or self.root.is_junction() or path.is_symlink():
            raise OSError("Blob storage must not contain filesystem links.")
        return path

    def put(self, data: bytes) -> str:
        if len(data) > self.max_bytes:
            raise ServiceError(ErrorCode.PAYLOAD_TOO_LARGE, "The artifact is too large.", 413)
        digest = content_digest(data)
        try:
            target = self._path(digest)
            self.root.mkdir(parents=True, exist_ok=True)
            if target.exists():
                self.read(digest, len(data))
                return digest
            descriptor, temporary = tempfile.mkstemp(prefix=".pending-", dir=self.root)
            try:
                with os.fdopen(descriptor, "wb") as output:
                    output.write(data)
                    output.flush()
                    os.fsync(output.fileno())
                os.replace(temporary, target)
            finally:
                Path(temporary).unlink(missing_ok=True)
            return digest
        except OSError as exc:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "Artifact storage is unavailable.", 503
            ) from exc

    def read(self, digest: str, byte_length: int) -> bytes:
        try:
            with self._path(digest).open("rb") as source:
                data = source.read(min(byte_length, self.max_bytes) + 1)
            if len(data) != byte_length or content_digest(data) != digest:
                raise OSError("Blob integrity check failed.")
            return data
        except OSError as exc:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The artifact bytes are missing or failed integrity verification.",
                503,
            ) from exc

    def remove(self, digest: str) -> None:
        """Called only with the exclusive maintenance gate and proven zero references."""
        self._path(digest).unlink(missing_ok=True)
