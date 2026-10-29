"""Git imports use an exact commit archive and never check out or execute package code."""

import shutil
import subprocess

import pytest

from zeekagent.domain.installations import (
    ArtifactSource,
    GitSource,
    InstallationSettings,
    LocalSource,
)
from zeekagent.modules.capabilities.files.internal.integrations.package_files import archive_files
from zeekagent.modules.capabilities.files.internal.integrations.package_sources import (
    capture_source,
)


async def no_artifact(identifier):
    raise AssertionError("No artifact was requested")


async def test_local_and_artifact_imports_produce_the_same_file_bytes(tmp_path):
    package = tmp_path / "package"
    package.mkdir()
    files = {"SKILL.md": b"Instructions", "reference.txt": b"Evidence"}
    for name, data in files.items():
        (package / name).write_bytes(data)

    async def artifact(identifier):
        assert identifier == "source"
        return archive_files(files)

    local = await capture_source(
        LocalSource(kind="local", path=str(package)),
        InstallationSettings(),
        tmp_path / "staging",
        no_artifact,
    )
    uploaded = await capture_source(
        ArtifactSource(kind="artifact", artifact_id="source"),
        InstallationSettings(),
        tmp_path / "staging",
        artifact,
    )
    assert local.files == uploaded.files == files


async def test_git_source_captures_selected_commit_without_checkout_or_later_changes(tmp_path):
    executable = shutil.which("git")
    if not executable:
        pytest.skip("Git is required for the real repository capture test")
    repository = tmp_path / "repository"
    repository.mkdir()

    def git(*args):
        result = subprocess.run(
            [executable, "-C", str(repository), *args], capture_output=True, check=True
        )
        return result.stdout.decode().strip()

    git("init")
    (repository / "SKILL.md").write_bytes(b"Original version")
    git("add", "SKILL.md")
    git("-c", "user.name=Test", "-c", "user.email=test@example.invalid", "commit", "-m", "Initial")
    first = git("rev-parse", "HEAD")
    (repository / "SKILL.md").write_bytes(b"Later worktree content")
    captured = await capture_source(
        GitSource(kind="git", url=repository.as_uri(), ref=first),
        InstallationSettings(),
        tmp_path / "staging",
        no_artifact,
    )
    assert captured.git_commit == first
    assert captured.files == {"SKILL.md": b"Original version"}
    assert (repository / "SKILL.md").read_bytes() == b"Later worktree content"
    assert not list((tmp_path / "staging").iterdir())
