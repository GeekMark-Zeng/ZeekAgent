"""Tree differences keep rename ambiguity, metadata and structural dependencies explicit."""

from zeekagent.application.change_diffs import advance_baseline, describe_changes
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.persistence.blobs import BlobStore
from zeekagent.persistence.file_snapshots import SnapshotContentStore


def test_duplicate_contents_are_not_guessed_as_renames(tmp_path):
    store = SnapshotContentStore(BlobStore(tmp_path, 4096))
    before = FileManifest(files=tuple(store.put_file(path, b"same") for path in ["a", "b"]))
    after = FileManifest(files=tuple(store.put_file(path, b"same") for path in ["c", "d"]))
    changes = describe_changes(before, after, store.blobs.read)
    assert [item.kind for item in changes] == ["delete", "delete", "add", "add"]


def test_edited_move_remains_a_complete_add_and_delete(tmp_path):
    store = SnapshotContentStore(BlobStore(tmp_path, 4096))
    before = FileManifest(files=(store.put_file("a", b"before"),))
    after = FileManifest(files=(store.put_file("b", b"after"),))
    changes = describe_changes(before, after, store.blobs.read)
    assert [(item.path, item.kind) for item in changes] == [("a", "delete"), ("b", "add")]


def test_executable_bit_and_empty_directories_enter_review(tmp_path):
    store = SnapshotContentStore(BlobStore(tmp_path, 4096))
    before = FileManifest(files=(store.put_file("script", b"body"),), directories=("old-empty",))
    after = FileManifest(
        files=(store.put_file("script", b"body", executable=True),), directories=("new-empty",)
    )
    changes = describe_changes(before, after, store.blobs.read)
    assert [(item.path, item.kind) for item in changes] == [
        ("new-empty", "add"),
        ("old-empty", "delete"),
        ("script", "modify"),
    ]
    assert changes[-1].before_hash == changes[-1].after_hash
    assert not changes[-1].before_state.executable
    assert changes[-1].after_state.executable
    assert advance_baseline(before, changes).canonical_bytes() == after.canonical_bytes()


def test_file_directory_replacement_has_explicit_review_dependencies(tmp_path):
    store = SnapshotContentStore(BlobStore(tmp_path, 4096))
    before = FileManifest(files=(store.put_file("folder/child", b"old"),))
    after = FileManifest(files=(store.put_file("folder", b"new"),))
    changes = describe_changes(before, after, store.blobs.read)
    assert changes[0].dependency_file_ids == [changes[1].id]
    assert changes[0].before_state.kind == "directory"
    assert changes[0].after_state.kind == "file"
