"""Task discovery and diffs use stable siblings while retaining owned edits."""

import os
from pathlib import Path

import pytest

from zeekagent.domain.content_search import ContentSearchInput
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.integrations.content_search import ContentSearch
from zeekagent.integrations.file_reads import ReadOnlyFiles
from zeekagent.persistence.blobs import BlobStore
from zeekagent.persistence.file_snapshots import SnapshotContentStore
from zeekagent.persistence.workspace_git import CaptureControl
from zeekagent.runtime.task_read_view import TaskReadView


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


def test_own_create_modify_delete_are_visible_without_publishing_to_siblings(view):
    (view.workspace.root / "owned.txt").write_text("own update\n", encoding="utf-8")
    (view.workspace.root / "new.txt").write_text("created\n", encoding="utf-8")
    view.refresh(CaptureControl(30))
    assert view.files.bytes("owned.txt", CaptureControl(30)).splitlines() == [b"own update"]
    assert view.files.bytes("new.txt", CaptureControl(30)).splitlines() == [b"created"]
    (view.workspace.root / "owned.txt").unlink()
    view.refresh(CaptureControl(30))
    assert not view.files.target("owned.txt").exists()


def test_repeated_refresh_avoids_rewriting_unchanged_content_and_detects_hidden_edits(
    view, monkeypatch
):
    writes = []
    original_write = Path.write_bytes

    def record_write(path, data):
        if path.is_relative_to(view.files.root):
            writes.append((path.name, len(data)))
        return original_write(path, data)

    monkeypatch.setattr(Path, "write_bytes", record_write)
    for _ in range(20):
        view.refresh(CaptureControl(30))
    assert writes == []

    live = view.workspace.root / "owned.txt"
    stat = live.stat()
    updated = live.read_bytes().replace(b"baseline", b"modified")
    assert len(updated) == stat.st_size
    # Equal size and a restored mtime must not make external edits invisible.
    live.write_bytes(updated)
    os.utime(live, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    view.refresh(CaptureControl(30))
    assert view.files.bytes("owned.txt", CaptureControl(30)) == updated
    assert writes == [("owned.txt", len(updated))]
    for _ in range(20):
        view.refresh(CaptureControl(30))
    assert writes == [("owned.txt", len(updated))]

    live.unlink()
    view.refresh(CaptureControl(30))
    assert not view.files.target("owned.txt").exists()
    live.write_bytes(updated)
    view.refresh(CaptureControl(30))
    assert view.files.bytes("owned.txt", CaptureControl(30)) == updated
    assert len(writes) == 2


def test_task_diff_only_contains_owned_changes_against_explicit_baseline(view):
    (view.workspace.root / "owned.txt").write_text("own update\n", encoding="utf-8")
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
    (view.workspace.root / "owned.txt").write_bytes(b"changed source\n")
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
