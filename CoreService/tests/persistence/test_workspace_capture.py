"""Real directory and native Git captures preserve the accepted working contents."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.working_copies import WorkingCopySettings
from zeekagent.persistence.blobs import BlobStore
from zeekagent.persistence.file_snapshots import SnapshotContentStore
from zeekagent.persistence.workspace_capture import StableCapture
from zeekagent.persistence.workspace_git import CaptureControl
from zeekagent.persistence.workspace_materialize import materialize


def native(root: Path, *args: str) -> bytes:
    result = subprocess.run(
        ["git", "-C", str(root), *args],
        capture_output=True,
        check=True,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )
    return result.stdout


def setup(tmp_path: Path, **limits: object) -> tuple[Path, SnapshotContentStore, StableCapture]:
    root = tmp_path / "project"
    root.mkdir()
    store = SnapshotContentStore(BlobStore(tmp_path / "data", 1024 * 1024))
    return (
        root,
        store,
        StableCapture(store, WorkingCopySettings.model_validate(limits), CaptureControl(30)),
    )


def capture(root: Path, engine: StableCapture, expected_git: bool = False):
    value = root.stat()
    return engine.capture(
        root, {"device": value.st_dev, "inode": value.st_ino}, expected_git=expected_git
    )


def init_git(root: Path) -> None:
    if not shutil.which("git"):
        pytest.skip("Native Git is unavailable.")
    native(root, "init")
    native(root, "config", "user.email", "test@example.invalid")
    native(root, "config", "user.name", "Test")
    native(root, "config", "core.autocrlf", "false")


def test_snapshot_respects_nested_ignores_defaults_and_exact_includes(tmp_path: Path) -> None:
    root, store, engine = setup(tmp_path, include=[".env", "node_modules/chosen"])
    (root / ".gitignore").write_text("*.log\n")
    (root / "nested").mkdir()
    (root / "nested/.gitignore").write_text("!keep.log\n")
    (root / "nested/keep.log").write_text("keep")
    (root / "nested/drop.log").write_text("drop")
    (root / ".env").write_text("explicit")
    (root / ".env.production").write_text("secret")
    (root / ".env.example").write_text("example")
    (root / "node_modules").mkdir()
    (root / "node_modules/chosen").write_text("chosen")
    (root / "node_modules/other").write_text("other")
    tree = capture(root, engine)
    paths = {entry.path for entry in store.verify(tree.manifest).files}
    assert paths == {
        ".gitignore",
        "nested/.gitignore",
        "nested/keep.log",
        ".env",
        ".env.example",
        "node_modules/chosen",
    }


def test_native_worktree_preserves_dirty_tracked_untracked_and_deletions(tmp_path: Path) -> None:
    root, store, engine = setup(tmp_path)
    init_git(root)
    (root / "tracked").write_bytes(b"committed\n")
    (root / "deleted").write_bytes(b"remove")
    (root / ".env").write_text("tracked secret")
    native(root, "add", ".")
    native(root, "commit", "-m", "baseline")
    original_head = native(root, "rev-parse", "HEAD")
    (root / "tracked").write_bytes(b"dirty\r\n")
    (root / "deleted").unlink()
    (root / "new.bin").write_bytes(b"\xff\x00")
    tree = capture(root, engine, True)
    assert tree.repository.kind == "worktree"
    target = tmp_path / "copies" / "attempt"
    materialize(
        root, target, tmp_path / "copies", tree.manifest, tree.repository, store, engine.control
    )
    assert (target / "tracked").read_bytes() == b"dirty\r\n"
    assert (target / "new.bin").read_bytes() == b"\xff\x00"
    assert not (target / "deleted").exists()
    assert not (target / ".env").exists()
    assert native(target, "rev-parse", "HEAD") == original_head
    assert native(root, "rev-parse", "HEAD") == original_head
    assert b" M tracked" in native(target, "status", "--porcelain")


@pytest.mark.parametrize("kind", ["unborn", "subdirectory", "linked"])
def test_git_repository_shapes_follow_confirmed_policy(tmp_path: Path, kind: str) -> None:
    root, store, engine = setup(tmp_path)
    init_git(root)
    (root / "folder").mkdir()
    (root / "folder/file").write_text("content")
    if kind != "unborn":
        native(root, "add", ".")
        native(root, "commit", "-m", "baseline")
    if kind == "subdirectory":
        root = root / "folder"
    elif kind == "linked":
        linked = tmp_path / "linked"
        native(root, "worktree", "add", "--detach", str(linked))
        root = linked
    tree = capture(root, engine, True)
    assert tree.repository.kind == ("worktree" if kind == "linked" else "snapshot")
    assert len(store.verify(tree.manifest).files) == 1


@pytest.mark.parametrize("kind", ["lfs", "sparse", "nested"])
def test_unsupported_repository_features_fail_explicitly(tmp_path: Path, kind: str) -> None:
    root, _, engine = setup(tmp_path)
    init_git(root)
    (root / "file").write_text("content")
    if kind == "lfs":
        (root / ".gitattributes").write_text("* filter=lfs\n")
    elif kind == "sparse":
        native(root, "config", "core.sparseCheckout", "true")
    else:
        (root / "nested").mkdir()
        init_git(root / "nested")
        (root / "nested/file").write_text("nested")
    with pytest.raises(ServiceError) as failure:
        capture(root, engine, True)
    assert failure.value.status_code == 422


@pytest.mark.parametrize(
    "limits", [{"max_file_bytes": 2}, {"max_total_bytes": 3}, {"max_files": 1}]
)
def test_capture_limits_fail_without_omitting_files(tmp_path: Path, limits: dict) -> None:
    root, _, engine = setup(tmp_path, **limits)
    (root / "one").write_bytes(b"one")
    (root / "two").write_bytes(b"two")
    with pytest.raises(ServiceError) as failure:
        capture(root, engine)
    assert failure.value.status_code == 413


def test_root_identity_change_is_rejected(tmp_path: Path) -> None:
    root, _, engine = setup(tmp_path)
    with pytest.raises(ServiceError) as failure:
        engine.capture(root, {"device": -1, "inode": -1}, expected_git=False)
    assert failure.value.status_code == 409


def test_capture_cancellation_stops_before_reading_files(tmp_path: Path) -> None:
    root, _, engine = setup(tmp_path)
    engine.control.stop.set()
    with pytest.raises(InterruptedError):
        capture(root, engine)


def test_materialization_cannot_overwrite_an_existing_target(tmp_path: Path) -> None:
    root, store, engine = setup(tmp_path)
    (root / "file").write_bytes(b"original")
    tree = capture(root, engine)
    with pytest.raises(ServiceError) as failure:
        materialize(root, root, tmp_path, tree.manifest, tree.repository, store, engine.control)
    assert failure.value.status_code == 409
    assert (root / "file").read_bytes() == b"original"


@pytest.mark.parametrize("continuous", [False, True])
def test_concurrent_edits_retry_stable_capture_or_fail_after_limit(
    tmp_path: Path, monkeypatch, continuous: bool
) -> None:
    root, store, engine = setup(tmp_path)
    (root / "file").write_bytes(b"initial")
    original = store.put_file
    calls = 0

    def put_file(path, data, *, executable=False):
        nonlocal calls
        result = original(path, data, executable=executable)
        calls += 1
        if calls == 1 or continuous:
            (root / "file").write_bytes(f"changed-{calls}".encode())
        return result

    monkeypatch.setattr(store, "put_file", put_file)
    if continuous:
        with pytest.raises(ServiceError) as failure:
            capture(root, engine)
        assert failure.value.status_code == 409
        assert calls == 3
    else:
        tree = capture(root, engine)
        assert store.read_file(tree.manifest, "file") == b"changed-1"
        assert calls == 2


def test_submodule_index_entry_is_rejected(tmp_path: Path) -> None:
    root, _, engine = setup(tmp_path)
    init_git(root)
    (root / "file").write_bytes(b"initial")
    native(root, "add", ".")
    native(root, "commit", "-m", "baseline")
    head = native(root, "rev-parse", "HEAD").strip().decode()
    native(root, "update-index", "--add", "--cacheinfo", f"160000,{head},submodule")
    with pytest.raises(ServiceError) as failure:
        capture(root, engine, True)
    assert failure.value.status_code == 422


def test_unexcluded_symlink_is_rejected(tmp_path: Path) -> None:
    root, _, engine = setup(tmp_path)
    (root / "target").write_bytes(b"content")
    try:
        (root / "link").symlink_to(root / "target")
    except OSError:
        pytest.skip("Symbolic link creation is not permitted on this host.")
    with pytest.raises(ServiceError) as failure:
        capture(root, engine)
    assert failure.value.details["path"] == "link"


def test_hardlinked_inputs_materialize_as_independent_files(tmp_path: Path) -> None:
    root, store, engine = setup(tmp_path)
    (root / "first").write_bytes(b"content")
    os.link(root / "first", root / "second")
    tree = capture(root, engine)
    target = tmp_path / "copies" / "attempt"
    materialize(
        root, target, tmp_path / "copies", tree.manifest, tree.repository, store, engine.control
    )
    (target / "first").write_bytes(b"modified")
    assert (target / "second").read_bytes() == b"content"
    assert (root / "first").read_bytes() == b"content"
