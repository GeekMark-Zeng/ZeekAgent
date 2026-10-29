"""Scoped content access handed to file capabilities by their trusted caller."""

from collections.abc import Iterable
from typing import Protocol

from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob, SnapshotFile


class BlobReader(Protocol):
    @property
    def max_bytes(self) -> int: ...

    def read(self, digest: str, byte_length: int) -> bytes: ...


class SnapshotWriter(Protocol):
    @property
    def blobs(self) -> BlobReader: ...

    def put_file(self, path: str, data: bytes, *, executable: bool = False) -> SnapshotFile: ...

    def publish(
        self, files: Iterable[SnapshotFile], *, directories: Iterable[str] = ()
    ) -> SnapshotBlob: ...

    def read_manifest(self, reference: SnapshotBlob) -> FileManifest: ...

    def read_file(self, reference: SnapshotBlob, path: str) -> bytes: ...

    def verify(self, reference: SnapshotBlob) -> FileManifest: ...
