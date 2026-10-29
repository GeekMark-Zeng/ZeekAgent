"""Observable file-tool behavior, bounds, and link handling."""

import pytest

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.files.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.internal.persistence.workspace_git import CaptureControl
from zeekagent.modules.storage.internal.persistence.blobs import content_digest


def test_text_read_keeps_unicode_line_boundaries_and_reports_next_line(tmp_path):
    (tmp_path / "text").write_bytes("first\r\n\u4e2d\u6587\nlast".encode())
    files = ReadOnlyFiles(tmp_path)
    assert files.read_file("text", 2, 1, CaptureControl(5)) == {
        "path": "text",
        "digest": content_digest((tmp_path / "text").read_bytes()),
        "text": "\u4e2d\u6587\n",
        "start_line": 2,
        "total_lines": 3,
        "next_line": 3,
    }


def test_scoped_filename_search_inherits_parent_ignores_and_keeps_copy_relative_paths(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / ".gitignore").write_text("*.log\n", encoding="utf-8")
    (tmp_path / "src/.gitignore").write_text("!keep.log\n", encoding="utf-8")
    for name in ("src/keep.log", "src/drop.log", "outside.log"):
        (tmp_path / name).write_text("data", encoding="utf-8")
    result = ReadOnlyFiles(tmp_path).search_files("*.log", 10, CaptureControl(5), start_path="src")
    assert result == {"paths": ["src/keep.log"], "truncated": False}


@pytest.mark.parametrize(
    "path", ["../outside", "/outside", "C:/outside", "a/../../b", ".git/config", "a/.GIT/config"]
)
def test_read_rejects_paths_outside_the_copy_and_git_metadata(tmp_path, path):
    with pytest.raises(ServiceError) as error:
        ReadOnlyFiles(tmp_path).read_file(path, 1, 10, CaptureControl(5))
    assert error.value.code == ErrorCode.PERMISSION_DENIED


@pytest.mark.parametrize("content", [b"\xff", b"binary\x00file"])
def test_binary_read_is_an_explicit_error(tmp_path, content):
    (tmp_path / "binary").write_bytes(content)
    with pytest.raises(ServiceError) as error:
        ReadOnlyFiles(tmp_path).read_file("binary", 1, 10, CaptureControl(5))
    assert error.value.code == ErrorCode.INVALID_REQUEST


def test_read_does_not_silently_cut_a_large_line(tmp_path):
    (tmp_path / "text").write_text("a" * 20)
    with pytest.raises(ServiceError) as error:
        ReadOnlyFiles(tmp_path, max_output_bytes=10).read_file("text", 1, 1, CaptureControl(5))
    assert error.value.code == ErrorCode.CAPACITY_EXCEEDED


def test_nested_ignore_rules_and_search_limit_are_observable(tmp_path):
    (tmp_path / "src").mkdir()
    (tmp_path / "ignored").mkdir()
    (tmp_path / ".gitignore").write_text("ignored/\n*.log\n")
    (tmp_path / "src/.gitignore").write_text("!keep.log\n")
    for path in ("src/keep.log", "src/drop.log", "ignored/hide.log", "visible.py"):
        (tmp_path / path).write_text("content")
    files = ReadOnlyFiles(tmp_path)
    assert files.search_files("*.log", 20, CaptureControl(5)) == {
        "paths": ["src/keep.log"],
        "truncated": False,
    }
    result = files.search_files("**", 1, CaptureControl(5))
    assert len(result["paths"]) == 1 and result["truncated"] is True


def test_listing_excludes_git_and_reports_limit(tmp_path):
    (tmp_path / ".git").write_text("gitdir: outside")
    (tmp_path / "a").mkdir()
    (tmp_path / "b").write_text("content")
    assert ReadOnlyFiles(tmp_path).list_directory(".", 1, CaptureControl(5)) == {
        "path": ".",
        "entries": [{"path": "a", "kind": "directory"}],
        "truncated": True,
    }


def test_link_read_is_denied_and_search_never_traverses_it(tmp_path):
    (tmp_path / "file").write_text("content")
    try:
        (tmp_path / "link").symlink_to(tmp_path / "file")
    except OSError:
        pytest.skip("The host does not permit creating symbolic links.")
    files = ReadOnlyFiles(tmp_path)
    with pytest.raises(ServiceError):
        files.read_file("link", 1, 10, CaptureControl(5))
    assert files.search_files("*", 20, CaptureControl(5))["paths"] == ["file"]


def test_cancelled_scan_stops_before_reading(tmp_path):
    control = CaptureControl(5)
    control.stop.set()
    with pytest.raises(InterruptedError):
        ReadOnlyFiles(tmp_path).search_files("*", 20, control)


def test_windows_path_aliases_cannot_address_git_metadata(tmp_path):
    (tmp_path / ".git").mkdir()
    (tmp_path / ".git/config").write_text("private metadata")
    with pytest.raises(ServiceError) as error:
        ReadOnlyFiles(tmp_path).read_file(".git./config", 1, 10, CaptureControl(5))
    assert error.value.code == ErrorCode.PERMISSION_DENIED
