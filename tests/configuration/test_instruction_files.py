"""Scoped instruction loading preserves source order and excludes unrelated directories."""

import pytest

from zeekagent.adapters.engines.runtime.execution.internal.configuration.instruction_files import (
    scoped_instructions,
)
from zeekagent.domain.errors import ServiceError


def test_rules_follow_ancestors_and_do_not_become_global(tmp_path):
    project, user = tmp_path / "project", tmp_path / "user"
    (project / "src" / "nested").mkdir(parents=True)
    (project / "other").mkdir()
    user.mkdir()
    (user / "AGENTS.md").write_text("User rules")
    (project / "AGENTS.md").write_text("Root rules")
    (project / "src" / "AGENTS.md").write_text("Source rules")
    (project / "other" / "AGENTS.md").write_text("Unrelated rules")
    documents = scoped_instructions(project, ["src/nested/new.py"], user_roots=[user])
    assert [item.content for item in documents] == ["User rules", "Root rules", "Source rules"]
    assert [item.scope_path for item in documents] == [None, "", "src"]
    assert len({item.id for item in documents}) == 3
    other = scoped_instructions(project, ["other"])
    assert [item.content for item in other] == ["Root rules", "Unrelated rules"]


def test_instruction_budget_and_traversal_are_rejected(tmp_path):
    (tmp_path / "AGENTS.md").write_text("Root rules")
    with pytest.raises(ServiceError) as error:
        scoped_instructions(tmp_path, ["file.py"], max_total_bytes=1)
    assert error.value.status_code == 413
    with pytest.raises(ServiceError) as error:
        scoped_instructions(tmp_path, ["../outside.py"])
    assert error.value.status_code == 403
