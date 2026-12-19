"""Delivery files come from settled effects in the authoritative workspace only."""

from datetime import UTC, datetime, timedelta

import pytest

from zeekagent.adapters.engines.langgraph.agent.internal.delivery.delivery_receipts import (
    coalesce_files,
)
from zeekagent.domain.operations import Operation


def state(value):
    return (
        None
        if value is None
        else {
            "kind": "file",
            "digest": "sha256:" + value * 64,
            "byte_length": 1,
            "executable": False,
        }
    )


def effect(
    index, before, after, *, copy="workspace", status="succeeded", tool="edit_file", **action
):
    return Operation.model_validate(
        {
            "id": f"effect-{index}",
            "created_at": datetime(2026, 10, 22, tzinfo=UTC) + timedelta(seconds=index),
            "updated_at": datetime(2026, 10, 22, tzinfo=UTC),
            "run_id": "run",
            "job_id": None,
            "generation": 1,
            "action_digest": "sha256:" + "f" * 64,
            "normalized_action": {
                "tool": tool,
                "changes": [
                    {"path": "game.js", "before_state": state(before), "after_state": state(after)}
                ],
                **action,
            },
            "target": {"path": "game.js"},
            "execution_context": {"mode": "trusted_local", "working_copy_id": copy},
            "status": status,
            "result": {"before_file_artifact_id": before, "after_file_artifact_id": after},
        }
    )


@pytest.mark.parametrize(
    "copy,status,kind",
    [
        ("private-candidate", "succeeded", "file"),
        ("workspace", "unknown", "file"),
        ("workspace", "failed", "file"),
        ("workspace", "succeeded", "external_file"),
    ],
)
def test_unsettled_private_and_external_effects_are_not_deliverables(copy, status, kind):
    assert (
        coalesce_files([effect(1, None, "a", copy=copy, status=status, kind=kind)], "workspace")
        == []
    )


def test_repeated_writes_keep_the_first_before_and_last_after():
    files = coalesce_files([effect(2, "b", "c"), effect(1, "a", "b")], "workspace")
    assert [
        (item["kind"], item["before_artifact_id"], item["after_artifact_id"], item["continuous"])
        for item in files
    ] == [("modify", "a", "c", True)]


def test_create_then_delete_and_reverted_modifications_have_no_net_artifact():
    assert coalesce_files([effect(1, None, "a"), effect(2, "a", None)], "workspace") == []
    assert coalesce_files([effect(1, "a", "b"), effect(2, "b", "a")], "workspace") == []


def test_intervening_changes_are_explicit_and_never_treated_as_a_continuous_diff():
    files = coalesce_files([effect(1, "a", "b"), effect(2, "c", "a")], "workspace")
    assert len(files) == 1
    assert files[0]["continuous"] is False


def test_publication_parent_and_its_applied_item_are_counted_once():
    parent = effect(1, None, "a", tool="publish_task_changes")
    item = effect(2, None, "a", tool="apply_publication_file", publication_operation_id=parent.id)
    files = coalesce_files([parent, item], "workspace")
    assert len(files) == 1
    assert files[0]["kind"] == "add"
    assert files[0]["continuous"] is True


def test_a_rename_is_not_lost_when_the_file_content_is_unchanged():
    move = effect(
        1,
        "a",
        "a",
        changes=[
            {
                "path": "renamed.js",
                "old_path": "game.js",
                "kind": "rename",
                "before_state": state("a"),
                "after_state": state("a"),
            }
        ],
    )
    files = coalesce_files([move], "workspace")
    assert [(item["path"], item["kind"]) for item in files] == [
        ("game.js", "delete"),
        ("renamed.js", "add"),
    ]


def test_implicit_parent_directories_are_not_reported_as_file_artifacts():
    write = effect(
        1,
        None,
        "a",
        changes=[
            {"path": "game", "before_state": None, "after_state": {"kind": "directory"}},
            {"path": "game.js", "before_state": None, "after_state": state("a")},
        ],
    )
    assert [item["path"] for item in coalesce_files([write], "workspace")] == ["game.js"]


@pytest.mark.parametrize("before_file", [False, True])
def test_file_directory_replacements_only_preview_the_file_side(before_file):
    directory = {"kind": "directory"}
    write = effect(
        1,
        "a",
        "b",
        changes=[
            {
                "path": "game.js",
                "before_state": state("a") if before_file else directory,
                "after_state": directory if before_file else state("b"),
            }
        ],
    )
    (file,) = coalesce_files([write], "workspace")
    assert file["kind"] == ("delete" if before_file else "add")
    assert file["before_artifact_id"] == ("a" if before_file else None)
    assert file["after_artifact_id"] == (None if before_file else "b")
