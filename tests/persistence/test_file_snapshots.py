"""Content snapshots preserve exact bytes and reject incomplete or corrupt history."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from zeekagent.adapters.storage.internal.persistence.blobs import BlobStore, content_digest
from zeekagent.adapters.storage.internal.persistence.file_snapshots import SnapshotContentStore
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob


@pytest.fixture
def store(tmp_path: Path) -> SnapshotContentStore:
    return SnapshotContentStore(BlobStore(tmp_path, max_bytes=8192))


def test_binary_text_and_empty_files_survive_store_restart(
    store: SnapshotContentStore, tmp_path: Path
) -> None:
    contents = {"src/code.py": b"print('hello')\r\n", "image.bin": b"\x00\xff", "empty": b""}
    files = [
        store.put_file(path, data, executable=path.endswith(".py"))
        for path, data in contents.items()
    ]
    reference = store.publish(files, directories=("empty-dir",))

    restarted = SnapshotContentStore(BlobStore(tmp_path, max_bytes=8192))
    manifest = restarted.verify(reference)
    assert manifest.directories == ("empty-dir",)
    assert {entry.path: entry.executable for entry in manifest.files} == {
        "src/code.py": True,
        "image.bin": False,
        "empty": False,
    }
    assert {path: restarted.read_file(reference, path) for path in contents} == contents


def test_manifest_identity_is_independent_of_enumeration_order(store: SnapshotContentStore) -> None:
    left = store.put_file("z.txt", b"same")
    right = store.put_file("a.txt", b"same")
    assert left.digest == right.digest
    first = store.publish((left, right), directories=("z-dir", "a-dir"))
    second = store.publish((right, left), directories=("a-dir", "z-dir"))
    assert first == second
    assert len(list(store.blobs.root.iterdir())) == 2


def test_new_content_does_not_change_previously_published_snapshot(
    store: SnapshotContentStore,
) -> None:
    first = store.publish((store.put_file("file", b"old"),))
    second = store.publish((store.put_file("file", b"new"),))
    assert first.digest != second.digest
    assert store.read_file(first, "file") == b"old"
    assert store.read_file(second, "file") == b"new"


def test_executable_bit_changes_snapshot_identity_without_copying_content(
    store: SnapshotContentStore,
) -> None:
    plain = store.publish((store.put_file("tool", b"body"),))
    executable = store.publish((store.put_file("tool", b"body", executable=True),))
    assert plain.digest != executable.digest
    assert (
        store.read_manifest(plain).files[0].digest
        == store.read_manifest(executable).files[0].digest
    )


@pytest.mark.parametrize(
    "path",
    [
        "",
        "/file",
        "../file",
        "a/../file",
        "a//file",
        "./file",
        "a\\file",
        "C:/file",
        "a:stream",
        "nul\x00file",
        ".git/config",
        "nested/.GIT/HEAD",
    ],
)
def test_invalid_keys_fail_before_publishing_bytes(store: SnapshotContentStore, path: str) -> None:
    with pytest.raises(ValidationError):
        store.put_file(path, b"body")
    assert not store.blobs.root.exists()


@pytest.mark.parametrize(
    "kind",
    [
        "duplicate_file",
        "duplicate_directory",
        "file_directory",
        "file_parent",
        "directory_under_file",
    ],
)
def test_conflicting_tree_entries_are_rejected(store: SnapshotContentStore, kind: str) -> None:
    entry = store.put_file("parent", b"body")
    files = (entry,)
    directories: tuple[str, ...] = ()
    if kind == "duplicate_file":
        files = (entry, entry)
    elif kind == "duplicate_directory":
        directories = ("directory", "directory")
    elif kind == "file_directory":
        directories = ("parent",)
    elif kind == "file_parent":
        files = (entry, store.put_file("parent/child", b"body"))
    else:
        directories = ("parent/child",)
    with pytest.raises(ValidationError):
        store.publish(files, directories=directories)


def test_publish_rejects_missing_content(store: SnapshotContentStore) -> None:
    entry = store.put_file("file", b"body")
    (store.blobs.root / entry.digest[7:]).unlink()
    with pytest.raises(ServiceError) as failure:
        store.publish((entry,))
    assert failure.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE
    assert list(store.blobs.root.iterdir()) == []


def test_read_and_verify_reject_corrupted_content(store: SnapshotContentStore) -> None:
    entry = store.put_file("file", b"body")
    reference = store.publish((entry,))
    (store.blobs.root / entry.digest[7:]).write_bytes(b"evil")
    for operation in (lambda: store.read_file(reference, "file"), lambda: store.verify(reference)):
        with pytest.raises(ServiceError) as failure:
            operation()
        assert failure.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE


def test_manifest_byte_corruption_is_rejected(store: SnapshotContentStore) -> None:
    reference = store.publish(())
    (store.blobs.root / reference.digest[7:]).write_bytes(b"{}")
    with pytest.raises(ServiceError) as failure:
        store.read_manifest(reference)
    assert failure.value.status_code == 503


@pytest.mark.parametrize(
    "payload",
    [
        b'{"files":[],"directories":[],"schema_version":2}',
        b'{"directories":[],"files":[],"schema_version":1,"unknown":true}',
        b'{"directories":[],"files":[],"schema_version":1,"schema_version":1}',
        b'{ "directories":[],"files":[],"schema_version":1}',
    ],
)
def test_persisted_manifest_requires_supported_canonical_schema(
    store: SnapshotContentStore, payload: bytes
) -> None:
    reference = SnapshotBlob(digest=store.blobs.put(payload), byte_length=len(payload))
    with pytest.raises(ServiceError) as failure:
        store.read_manifest(reference)
    assert failure.value.status_code == 503


def test_same_digest_with_conflicting_length_is_not_skipped(store: SnapshotContentStore) -> None:
    entry = store.put_file("file", b"body")
    other = entry.model_dump() | {"path": "second", "byte_length": 3}
    with pytest.raises(ServiceError) as failure:
        store.publish((entry, type(entry).model_validate(other)))
    assert failure.value.status_code == 503


def test_unknown_file_does_not_resolve_against_host_paths(store: SnapshotContentStore) -> None:
    reference = store.publish(())
    with pytest.raises(ServiceError) as failure:
        store.read_file(reference, "../../outside")
    assert failure.value.code == ErrorCode.RESOURCE_NOT_FOUND


def test_manifest_contains_references_instead_of_file_bodies(store: SnapshotContentStore) -> None:
    entry = store.put_file("\u6587\u4ef6.txt", b"private body")
    reference = store.publish((entry,))
    data = store.blobs.read(reference.digest, reference.byte_length)
    assert b"private body" not in data
    assert json.loads(data)["files"][0]["digest"] == content_digest(b"private body")
    assert store.read_file(reference, "\u6587\u4ef6.txt") == b"private body"


def test_manifest_and_nested_entries_are_immutable(store: SnapshotContentStore) -> None:
    entry = store.put_file("file", b"body")
    manifest = FileManifest(files=(entry,))
    with pytest.raises(ValidationError):
        manifest.files = ()
    with pytest.raises(ValidationError):
        entry.path = "other"
