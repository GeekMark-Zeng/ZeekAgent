"""Task discovery and diffs use stable siblings while retaining owned edits."""

import os

import pytest

from zeekagent.adapters.engines.runtime.execution.internal.runtime.task_read_view import (
    TaskReadView,
)
from zeekagent.adapters.filesystem.internal.integrations.content_search import ContentSearch
from zeekagent.adapters.filesystem.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.adapters.filesystem.internal.integrations.file_writes import FileWrites
from zeekagent.adapters.filesystem.internal.persistence.workspace_git import CaptureControl
from zeekagent.adapters.storage.internal.persistence.blobs import BlobStore, content_digest
from zeekagent.adapters.storage.internal.persistence.file_snapshots import SnapshotContentStore
from zeekagent.domain.content_search import ContentSearchInput
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.file_snapshots import FileManifest


@pytest.fixture
def view(tmp_path):
    root = tmp_path / "workspace"
    root.mkdir()
    (root / "owned.txt").write_text("own baseline\n", encoding="utf-8")
    (root / "sibling.txt").write_text("shared baseline\n", encoding="utf-8")
    store = SnapshotContentStore(BlobStore(tmp_path / "data", 4 * 1024 * 1024))
    baseline = FileManifest(
        files=tuple(store.put_file(path.name, path.read_bytes()) for path in root.iterdir())
    )
    result = TaskReadView(
        ReadOnlyFiles(root), store, baseline, ["owned.txt", "new.txt"], CaptureControl(30)
    )
    try:
        yield result
    finally:
        result.close()


def test_reads_and_search_exclude_sibling_intermediate_changes_and_new_files(view):
    (view.workspace.root / "sibling.txt").write_text("SECRET intermediate\n", encoding="utf-8")
    (view.workspace.root / "sibling-new.txt").write_text("SECRET addition\n", encoding="utf-8")
    view.refresh(CaptureControl(30))
    assert view.files.bytes("sibling.txt", CaptureControl(30)).splitlines() == [b"shared baseline"]
    assert view.files.search_files("**", 100, CaptureControl(30))["paths"] == [
        "owned.txt",
        "sibling.txt",
    ]
    result = ContentSearch(view.files).execute(
        ContentSearchInput(pattern="SECRET"),
        CaptureControl(30),
        None,
    )
    assert result["matches"] == []


def test_source_copy_uses_only_frozen_sibling_bytes_and_keeps_destination_private(view):
    frozen = view.files.bytes("sibling.txt", CaptureControl(30))
    (view.workspace.root / "sibling.txt").write_bytes(b"unaccepted live sibling edit")
    view.refresh(CaptureControl(30))
    writes = FileWrites(view.files, view.store)
    control = CaptureControl(30)
    prepared = writes.prepare(
        "write_file",
        {"path": "new.txt", "source_path": "sibling.txt", "source_digest": content_digest(frozen)},
        control,
    )
    writes.check(prepared, control)
    writes.apply(prepared, control)
    assert view.files.bytes("new.txt", control) == frozen
    assert not (view.workspace.root / "new.txt").exists()


def test_own_create_modify_delete_are_visible_without_publishing_to_siblings(view):
    (view.files.root / "owned.txt").write_text("own update\n", encoding="utf-8")
    (view.files.root / "new.txt").write_text("created\n", encoding="utf-8")
    view.refresh(CaptureControl(30))
    assert view.files.bytes("owned.txt", CaptureControl(30)).splitlines() == [b"own update"]
    assert view.files.bytes("new.txt", CaptureControl(30)).splitlines() == [b"created"]
    (view.files.root / "owned.txt").unlink()
    view.refresh(CaptureControl(30))
    assert not view.files.target("owned.txt").exists()


def test_refresh_never_imports_external_changes_to_owned_paths(view):
    live = view.workspace.root / "owned.txt"
    live.write_bytes(b"external project edit")
    view.refresh(CaptureControl(30))
    assert view.files.bytes("owned.txt", CaptureControl(30)).splitlines() == [b"own baseline"]
    live.unlink()
    view.refresh(CaptureControl(30))
    assert view.files.bytes("owned.txt", CaptureControl(30)).splitlines() == [b"own baseline"]


def test_task_diff_only_contains_owned_changes_against_explicit_baseline(view):
    (view.files.root / "owned.txt").write_text("own update\n", encoding="utf-8")
    (view.workspace.root / "sibling.txt").write_text("secret update\n", encoding="utf-8")
    view.refresh(CaptureControl(30))
    result = view.git_read("git_diff", {}, CaptureControl(30))
    assert result["comparison"] == "task_baseline"
    assert "+own update" in result["diff"]
    assert "secret" not in result["diff"]
    assert result["changes"] == [{"path": "owned.txt", "status": "modified"}]


def test_repeated_status_and_diff_reuse_verified_baseline_bytes(view, monkeypatch):
    reads = []
    original_read = view.store.blobs.read

    def record_read(digest, length):
        reads.append(length)
        return original_read(digest, length)

    monkeypatch.setattr(view.store.blobs, "read", record_read)
    (view.files.root / "owned.txt").write_bytes(b"changed source\n")
    view.refresh(CaptureControl(30))
    for _ in range(10):
        status = view.git_read("git_status", {}, CaptureControl(30))
        diff = view.git_read("git_diff", {}, CaptureControl(30))
        assert status["changes"] == [{"path": "owned.txt", "status": "modified"}]
        assert "-own baseline\n+changed source\n" in diff["diff"].replace("\r\n", "\n")
    assert reads == []


def test_live_git_index_and_history_are_not_exposed_as_task_snapshot(view):
    with pytest.raises(ServiceError, match="Live Git"):
        view.git_read("git_diff", {"comparison": "staged"}, CaptureControl(30))
    with pytest.raises(ServiceError, match="Live Git"):
        view.git_read("git_log", {}, CaptureControl(30))


@pytest.mark.skipif(os.path.normcase("FILE") != "file", reason="Case-insensitive view filesystem")
def test_case_aliases_cannot_silently_replace_snapshot_content(view):
    baseline = FileManifest(
        files=(
            view.store.put_file("Case.txt", b"first"),
            view.store.put_file("case.txt", b"second"),
        )
    )
    with pytest.raises(ServiceError, match="aliases unsupported"):
        TaskReadView(view.workspace, view.store, baseline, [], CaptureControl(30))
