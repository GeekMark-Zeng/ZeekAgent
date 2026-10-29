"""Package publication is a recoverable rename and never overwrites another directory."""

from pathlib import Path

import pytest

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.installations import InstallationSettings
from zeekagent.modules.capabilities.processes.internal.integrations.package_installation import (
    prepare_content,
    publish_content,
)


def test_prepared_content_is_hidden_and_published_idempotently(tmp_path):
    target = tmp_path / "skills" / "example"
    files = {"SKILL.md": b"Definition", "references/data": b"Evidence"}
    prepared = prepare_content(target, "plan", files, set(), InstallationSettings())
    assert not target.exists()
    assert Path(prepared["content"]).parent.name.startswith(".")
    publish_content(prepared)
    publish_content(prepared)
    assert (target / "references" / "data").read_bytes() == b"Evidence"


def test_new_directory_at_target_is_not_overwritten(tmp_path):
    target = tmp_path / "skills" / "example"
    prepared = prepare_content(
        target, "plan", {"SKILL.md": b"Definition"}, set(), InstallationSettings()
    )
    target.mkdir()
    (target / "user.txt").write_bytes(b"Keep this")
    with pytest.raises(ServiceError) as failure:
        publish_content(prepared)
    assert failure.value.code == ErrorCode.DEPENDENCY_CONFLICT
    assert (target / "user.txt").read_bytes() == b"Keep this"


def test_linked_ancestor_is_rejected_before_creating_any_directories(tmp_path, monkeypatch):
    anchor = tmp_path / "linked"
    target = anchor / "new-parent" / "skill"
    original = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == anchor or original(path))
    with pytest.raises(ServiceError):
        prepare_content(target, "plan", {"SKILL.md": b"Definition"}, set(), InstallationSettings())
    assert not anchor.exists()
