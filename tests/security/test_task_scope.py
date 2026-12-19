"""File scopes constrain concrete effects without granting any other authority."""

import pytest
from pydantic import ValidationError

from zeekagent.adapters.storage.internal.persistence.task_scope_admission import (
    TaskScopeDenied,
    check_file,
)
from zeekagent.domain.task_constraints import (
    ScopeAllow,
    ScopeTarget,
    TaskConstraintState,
    TaskRestriction,
    WriteScope,
)


def restricted():
    return TaskConstraintState(
        scope_id="development",
        restrictions=[
            TaskRestriction(
                id=1,
                source_ids=["input"],
                evidence="src/ui",
                write_scope=WriteScope(
                    allow=[
                        ScopeAllow(kind="subtree", path="src/ui", operations=["create", "write"]),
                        ScopeAllow(kind="file", path="package.json", operations=["write"]),
                    ],
                    deny=[ScopeTarget(kind="subtree", path="src/ui/generated")],
                ),
            )
        ],
    )


@pytest.mark.parametrize(
    "path,effect,allowed",
    [
        ("src/ui/Button.tsx", "write", True),
        ("src/ui/dialog/new.tsx", "create", True),
        ("src/ui/generated/types.ts", "write", False),
        ("src/ui-backup/Button.tsx", "write", False),
        ("package.json", "write", True),
        ("package.json", "create", False),
        ("src/ui/Button.tsx", "delete", False),
    ],
)
def test_effect_is_within_explicit_targets_and_operations(path, effect, allowed):
    assert restricted().permits(path, effect) is allowed


@pytest.mark.parametrize(
    "path", ["../escape", "/absolute", "src//file", "src/./file", "src/*.ts", "C:/file"]
)
def test_scope_rejects_ambiguous_or_escaping_paths(path):
    with pytest.raises(ValidationError):
        ScopeTarget(kind="file", path=path)


def test_recursive_delete_cannot_remove_excluded_descendants():
    state = restricted()
    state.restrictions[0].write_scope.allow[0].operations.append("delete")
    assert not state.permits("src/ui", "delete", recursive=True)


def test_case_alias_does_not_bypass_a_windows_exclusion():
    assert not restricted().permits("src/ui/GENERATED/new.ts", "create", fold_exclusions=True)


def test_excluded_file_cannot_be_used_as_a_new_parent_directory():
    state = restricted()
    state.restrictions[0].write_scope.deny = [ScopeTarget(kind="file", path="src/ui/private.json")]
    assert not state.permits("src/ui/private.json/child.txt", "create")


def test_new_input_closes_writes_even_when_old_scope_allowed_them(tmp_path):
    state = restricted()
    state.sequence = 1
    with pytest.raises(TaskScopeDenied, match="New user input"):
        check_file(state, tmp_path, "src/ui/new.ts", "create")


def test_hard_link_cannot_modify_an_out_of_scope_alias(tmp_path):
    (tmp_path / "src/ui").mkdir(parents=True)
    outside = tmp_path / "outside.txt"
    outside.write_text("original")
    (tmp_path / "src/ui/alias.txt").hardlink_to(outside)
    with pytest.raises(TaskScopeDenied):
        check_file(restricted(), tmp_path, "src/ui/alias.txt", "write")
    assert outside.read_text() == "original"
