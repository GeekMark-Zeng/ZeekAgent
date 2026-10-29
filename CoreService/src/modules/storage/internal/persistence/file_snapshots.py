"""Verified snapshot contents sharing the artifact content-addressed store.

This synchronous primitive does not capture or restore host directories. Application
services must retain every referenced blob before exposing a snapshot as ready.
"""

from collections.abc import Iterable

from pydantic import ValidationError

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob, SnapshotFile
from zeekagent.modules.contracts.api.blob_identity import content_digest
from zeekagent.modules.storage.internal.persistence.blobs import BlobStore


class SnapshotContentStore:
    def __init__(self, blobs: BlobStore) -> None:
        self.blobs = blobs

    def put_file(self, path: str, data: bytes, *, executable: bool = False) -> SnapshotFile:
        entry = SnapshotFile(
            path=path,
            digest=content_digest(data),
            byte_length=len(data),
            executable=executable,
        )
        self.blobs.put(data)
        return entry

    def publish(
        self, files: Iterable[SnapshotFile], *, directories: Iterable[str] = ()
    ) -> SnapshotBlob:
        manifest = FileManifest(files=tuple(files), directories=tuple(directories))
        verified: set[tuple[str, int]] = set()
        for entry in manifest.files:
            identity = (entry.digest, entry.byte_length)
            if identity not in verified:
                self.blobs.read(*identity)
                verified.add(identity)
        data = manifest.canonical_bytes()
        return SnapshotBlob(digest=self.blobs.put(data), byte_length=len(data))

    def read_manifest(self, reference: SnapshotBlob) -> FileManifest:
        data = self.blobs.read(reference.digest, reference.byte_length)
        try:
            manifest = FileManifest.model_validate_json(data)
            if manifest.canonical_bytes() != data:
                raise ValueError("The manifest encoding is not canonical.")
            return manifest
        except (ValidationError, ValueError) as exc:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The snapshot manifest failed integrity verification.",
                503,
            ) from exc

    def read_file(self, reference: SnapshotBlob, path: str) -> bytes:
        manifest = self.read_manifest(reference)
        for entry in manifest.files:
            if entry.path == path:
                return self.blobs.read(entry.digest, entry.byte_length)
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Snapshot file not found.", 404)

    def verify(self, reference: SnapshotBlob) -> FileManifest:
        """Verify all bytes, including entries not yet requested by a reader."""
        manifest = self.read_manifest(reference)
        verified: set[tuple[str, int]] = set()
        for entry in manifest.files:
            identity = (entry.digest, entry.byte_length)
            if identity not in verified:
                self.blobs.read(*identity)
                verified.add(identity)
        return manifest
