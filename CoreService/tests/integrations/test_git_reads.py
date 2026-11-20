"""Real Git inspection without shared-index writes or executable configuration."""

import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from tests.persistence.test_workspace_capture import init_git, native
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.files.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.internal.integrations.git_read_view import GitReadView
from zeekagent.modules.capabilities.files.internal.integrations.git_reads import GitReads
from zeekagent.modules.capabilities.files.internal.persistence.workspace_git import CaptureControl


@pytest.fixture
def repository(tmp_path):
    original = tmp_path / "original"
    original.mkdir()
    init_git(original)
    (original / "file.txt").write_bytes(b"first\n")
    (original / "other.txt").write_bytes(b"other\n")
    native(original, "add", ".")
    native(original, "commit", "-m", "Initial commit")
    copy = tmp_path / "copy"
    native(original, "worktree", "add", "--detach", str(copy), "HEAD")
    return original, copy, GitReads(ReadOnlyFiles(copy))


def query(repository, name, **arguments):
    return repository[2].execute(name, arguments, CaptureControl(10))


def test_status_reads_index_and_copy_without_refreshing_original_metadata(repository):
    original, copy, _ = repository
    (copy / "file.txt").write_bytes(b"staged\n")
    native(copy, "add", "file.txt")
    (copy / "file.txt").write_bytes(b"worktree\n")
    (copy / "new.txt").write_bytes(b"new\n")
    (copy / "other.txt").unlink()
    index = Path(os.fsdecode(native(copy, "rev-parse", "--absolute-git-dir")).strip()) / "index"
    before = (index.read_bytes(), index.stat().st_mtime_ns)
    result = query(repository, "git_status")
    assert {item["path"]: item["status"] for item in result["entries"]} == {
        "file.txt": "MM",
        "other.txt": " D",
        "new.txt": "??",
    }
    assert result["truncated"] is False
    assert result["scope"] == "session_copy"
    assert (index.read_bytes(), index.stat().st_mtime_ns) == before
    assert (original / "file.txt").read_bytes() == b"first\n"


@pytest.mark.parametrize(
    "comparison,removed,added",
    [
        ("head", "first", "worktree"),
        ("staged", "first", "staged"),
        ("unstaged", "staged", "worktree"),
    ],
)
def test_diff_distinguishes_head_staged_and_unstaged(repository, comparison, removed, added):
    _, copy, _ = repository
    (copy / "file.txt").write_bytes(b"staged\n")
    native(copy, "add", "file.txt")
    (copy / "file.txt").write_bytes(b"worktree\n")
    (copy / "new.txt").write_text("untracked content")
    result = query(repository, "git_diff", comparison=comparison)
    assert "-" + removed + "\n" in result["diff"]
    assert "+" + added + "\n" in result["diff"]
    assert "untracked content" not in result["diff"]
    assert result["includes_untracked"] is False


def test_log_follows_copy_head_and_pages_without_original_later_commits(repository):
    original, copy, _ = repository
    native(copy, "commit", "--allow-empty", "-m", "Second commit")
    native(original, "commit", "--allow-empty", "-m", "Original only")
    first = query(repository, "git_log", limit=1)
    second = query(repository, "git_log", limit=1, skip=first["next_skip"])
    assert first["commits"][0]["subject"] == "Second commit"
    assert first["commits"][0]["id"] == first["head"]
    assert first["truncated"] is True
    assert second["commits"][0]["subject"] == "Initial commit"
    assert second["next_skip"] is None
    assert second["truncated"] is False


def test_log_preserves_empty_commit_subject(repository):
    native(repository[1], "commit", "--allow-empty", "--allow-empty-message", "-m", "")
    result = query(repository, "git_log", limit=1)
    assert result["commits"][0]["subject"] == ""


def test_literal_path_scope_does_not_expand_glob_or_options(repository):
    _, copy, _ = repository
    (copy / "file.txt").write_bytes(b"changed\n")
    (copy / "--stat").write_bytes(b"literal name")
    assert query(repository, "git_diff", path="*.txt")["diff"] == ""
    assert query(repository, "git_status", path="--stat")["entries"] == [
        {"path": "--stat", "status": "??"}
    ]
    assert query(repository, "git_log", path="missing.txt")["commits"] == []


@pytest.mark.parametrize("path", ["../original", ".git", ".git/config"])
def test_git_path_cannot_escape_or_select_metadata(repository, path):
    with pytest.raises(ServiceError) as error:
        query(repository, "git_diff", path=path)
    assert error.value.code == ErrorCode.PERMISSION_DENIED


def test_status_respects_copy_gitignore_and_explicit_limit(repository):
    _, copy, _ = repository
    (copy / ".gitignore").write_text("*.cache\n")
    (copy / "a.cache").write_text("ignored")
    (copy / "a.txt").write_text("visible")
    result = query(repository, "git_status", limit=1)
    assert result["entries"] == [{"path": ".gitignore", "status": "??"}]
    assert result["truncated"] is True
    assert "a.cache" not in {item["path"] for item in query(repository, "git_status")["entries"]}


def test_binary_diff_uses_notice_and_large_text_preview_is_explicitly_truncated(repository):
    _, copy, _ = repository
    (copy / "file.txt").write_bytes(b"\x00\xff")
    result = query(repository, "git_diff", path="file.txt")
    assert "Binary files" in result["diff"]
    (copy / "file.txt").write_bytes(b"large line\n" * 9000)
    result = query(repository, "git_diff", path="file.txt")
    assert result["truncated"] is True
    assert len(result["diff"].encode()) <= 48 * 1024
    assert result["diff"].endswith("\n")


def test_repo_helpers_and_inherited_git_configuration_are_not_executed(
    repository, tmp_path, monkeypatch
):
    original, copy, _ = repository
    script = tmp_path / "helper.py"
    marker = tmp_path / "invoked"
    script.write_text(
        "from pathlib import Path\nimport sys\n"
        "Path(sys.argv[1]).write_text('invoked')\nraise SystemExit(7)\n"
    )
    command = " ".join(
        shlex.quote(str(path).replace("\\", "/")) for path in (Path(sys.executable), script, marker)
    )
    (copy / ".gitattributes").write_text("*.txt filter=external diff=external\n")
    (copy / "file.txt").write_bytes(b"changed\n")
    for key in [
        "filter.external.clean",
        "filter.external.process",
        "diff.external.command",
        "diff.external.textconv",
        "core.fsmonitor",
    ]:
        native(original, "config", key, command)
    native(original, "config", "filter.external.required", "true")
    global_config = tmp_path / "global.config"
    global_config.write_text("[core]\nfsmonitor = " + command + "\n")
    original_email = native(original, "config", "--get", "user.email")
    with monkeypatch.context() as scoped:
        # On Windows, restoring an inherited empty value via putenv can remove it
        # from native child environments. Append our own pair without touching existing entries.
        position = int(os.environ.get("GIT_CONFIG_COUNT") or "0")
        scoped.setenv("GIT_CONFIG_GLOBAL", str(global_config))
        scoped.setenv("GIT_EXTERNAL_DIFF", command)
        scoped.setenv("GIT_INDEX_FILE", str(tmp_path / "poison-index"))
        scoped.setenv("GIT_CONFIG_COUNT", str(position + 1))
        scoped.setenv(f"GIT_CONFIG_KEY_{position}", "core.fsmonitor")
        scoped.setenv(f"GIT_CONFIG_VALUE_{position}", command)
        assert query(repository, "git_status")["entries"]
        assert "+changed" in query(repository, "git_diff")["diff"]
        assert query(repository, "git_log")["commits"][0]["subject"] == "Initial commit"
    assert not marker.exists()
    assert not (tmp_path / "poison-index").exists()
    assert native(original, "config", "--get", "user.email") == original_email


def test_cancelled_query_does_not_spawn_or_modify_metadata(repository):
    control = CaptureControl(10)
    control.stop.set()
    with pytest.raises(InterruptedError):
        repository[2].execute("git_status", {}, control)


def test_missing_git_has_explicit_dependency_error(repository, monkeypatch):
    monkeypatch.setenv("PATH", "")
    with pytest.raises(ServiceError) as error:
        query(repository, "git_status")
    assert error.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE


def test_changed_worktree_backlink_is_rejected(repository):
    _, copy, _ = repository
    directory = Path(os.fsdecode(native(copy, "rev-parse", "--absolute-git-dir")).strip())
    (directory / "gitdir").write_text(str(copy.parent / "elsewhere/.git"))
    with pytest.raises(ServiceError) as error:
        query(repository, "git_status")
    assert error.value.code == ErrorCode.DEPENDENCY_UNAVAILABLE


def test_history_paging_rejects_changed_head(repository):
    first = query(repository, "git_log", limit=1)
    native(repository[1], "commit", "--allow-empty", "-m", "Later")
    with pytest.raises(ServiceError) as error:
        query(repository, "git_log", skip=1, expected_head=first["head"])
    assert error.value.code == ErrorCode.MERGE_CONFLICT


def test_index_change_during_read_rejects_the_result(repository, monkeypatch):
    copy = repository[1]
    directory = Path(os.fsdecode(native(copy, "rev-parse", "--absolute-git-dir")).strip())
    run = GitReadView.run

    def change_index(self, args, control):
        data = run(self, args, control)
        (directory / "index").write_bytes(b"changed outside the service")
        return data

    monkeypatch.setattr(GitReadView, "run", change_index)
    with pytest.raises(ServiceError) as error:
        query(repository, "git_status")
    assert error.value.code == ErrorCode.MERGE_CONFLICT


@pytest.mark.parametrize("output", [False, True])
def test_timeout_and_excess_output_terminate_and_reap_the_process(repository, monkeypatch, output):
    import zeekagent.modules.capabilities.files.internal.integrations.git_read_view as adapter

    spawn = subprocess.Popen
    processes = []

    def controlled_process(args, **kwargs):
        script = "import time; time.sleep(60)"
        if output:
            script = (
                "import sys; sys.stdout.buffer.write(b'x' * (5 * 1024 * 1024)); sys.stdout.flush()"
            )
        process = spawn([sys.executable, "-c", script], **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(adapter.subprocess, "Popen", controlled_process)
    with pytest.raises(ServiceError if output else TimeoutError) as error:
        repository[2].execute("git_status", {}, CaptureControl(10 if output else 1))
    if output:
        assert error.value.code == ErrorCode.CAPACITY_EXCEEDED
    assert len(processes) == 1
    assert processes[0].poll() is not None


def test_sha256_repository_objects_are_read_using_the_correct_format(tmp_path):
    root = tmp_path / "sha256"
    root.mkdir()
    native(root, "init", "--object-format=sha256")
    native(root, "config", "user.name", "Test")
    native(root, "config", "user.email", "test@example.invalid")
    (root / "file.txt").write_bytes(b"first\n")
    native(root, "add", ".")
    native(root, "commit", "-m", "SHA256 commit")
    copy = tmp_path / "copy"
    native(root, "worktree", "add", "--detach", str(copy), "HEAD")
    repository = root, copy, GitReads(ReadOnlyFiles(copy))
    assert query(repository, "git_status")["entries"] == []
    result = query(repository, "git_log")
    assert len(result["head"]) == 64
    assert result["commits"][0]["subject"] == "SHA256 commit"


@pytest.mark.parametrize(
    "subject,reason",
    [(b"ordinary", "offset_limit"), (b"x" * 50000, "entry_too_large")],
    ids=["offset-limit", "large-subject"],
)
def test_log_does_not_offer_an_unusable_continuation(repository, monkeypatch, subject, reason):
    def log_output(self, args, control):
        return (
            b"\0".join([self.head.encode(), b"", b"Test", b"2026-09-07T00:00:00Z", subject, b""])
            * 2
        )

    monkeypatch.setattr(GitReadView, "run", log_output)
    result = query(repository, "git_log", skip=10000, limit=1)
    assert result["truncated"] is True
    assert result["next_skip"] is None
    assert result["continuation_unavailable"] == reason
