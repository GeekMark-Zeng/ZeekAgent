"""Managed copy reclamation cannot follow a forged path into the original project."""

import shutil
import subprocess

import pytest

from zeekagent.persistence.lifecycle_files import remove_copy


def test_git_copy_cleanup_unregisters_only_the_owned_worktree(tmp_path_factory):
    tmp_path = tmp_path_factory.mktemp("gc")
    executable = shutil.which("git")
    if executable is None:
        pytest.skip("Git is required for this temporary-repository fixture")
    source = tmp_path / "original"
    source.mkdir()

    def git(*args):
        return subprocess.run(
            [executable, "-C", str(source), *args], check=True, capture_output=True
        ).stdout

    git("init")
    git("config", "core.longpaths", "true")
    (source / "keep.txt").write_text("Original data", encoding="utf-8")
    git("add", "keep.txt")
    git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "Fixture")
    data = tmp_path / "data"
    workspace_id, copy_id = "workspace_" + "1" * 32, "copy_" + "2" * 32
    root = data / "workspaces" / workspace_id / "copies" / copy_id
    root.mkdir(parents=True)
    target = root / ("attempt_" + "3" * 32)
    git("worktree", "add", "--detach", str(target), "HEAD")
    (target / "keep.txt").write_text("Discard private change", encoding="utf-8")
    stat = source.stat()
    remove_copy(
        data,
        {
            "id": copy_id,
            "workspace_id": workspace_id,
            "source_root": str(source),
            "source_identity": {"device": stat.st_dev, "inode": stat.st_ino},
        },
    )
    assert not target.exists()
    assert (source / "keep.txt").read_text(encoding="utf-8") == "Original data"
    assert git("worktree", "list", "--porcelain").count(b"worktree ") == 1


def test_cleanup_rejects_a_forged_copy_identifier_without_touching_original(tmp_path):
    original = tmp_path / "keep.txt"
    original.write_text("Keep", encoding="utf-8")
    with pytest.raises(ValueError, match="Invalid managed"):
        remove_copy(tmp_path, {"workspace_id": "workspace_" + "1" * 32, "id": "../../.."})
    assert original.read_text(encoding="utf-8") == "Keep"
