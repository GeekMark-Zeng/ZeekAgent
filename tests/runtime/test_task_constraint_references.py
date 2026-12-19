"""Existing task files can be referenced unambiguously without repeating their full paths."""

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import json_stream
from tests.runtime.test_task_constraints import is_scope_request, scope_decision
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest
from zeekagent.domain.runs import TurnCreate


async def prepare_repair(execution, tmp_path, instruction, *, duplicate=False, hardlink=False):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    analyses = calls = 0

    async def respond(payload):
        nonlocal analyses, calls
        if is_scope_request(payload):
            analyses += 1
            if analyses == 1:
                return json_stream(
                    scope_decision(
                        evidence="Create the game in game.",
                        allow=[
                            {"kind": "subtree", "path": "game", "operations": ["create", "write"]}
                        ],
                    )
                )
            return json_stream(
                scope_decision(
                    evidence=instruction,
                    allow=[{"kind": "file", "path": "game/README.md", "operations": ["write"]}],
                )
            )
        calls += 1
        if calls == 1:
            files = [("game/README.md", "400 seconds"), ("game/app.js", "unchanged")]
            if duplicate:
                files.append(("game/other/README.md", "another document"))
            return tool_stream(
                [("write_file", {"path": path, "content": content}) for path, content in files]
            )
        if calls == 3:
            return tool_stream(
                [
                    (
                        "edit_file",
                        {
                            "path": path,
                            "expected_digest": content_digest(old.encode()),
                            "edits": [{"old_text": old, "new_text": new}],
                        },
                    )
                    for path, old, new in [
                        ("game/README.md", "400 seconds", "400 units (about 160 seconds)"),
                        ("game/app.js", "unchanged", "forbidden"),
                    ]
                ]
            )
        return chat_stream()

    transport(execution, respond)
    first = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "Create the game in game."}]}
        ),
        "initial-game",
    )
    await driver.execute(await runs.claim("initial-game"))
    original = await runs.get(first.body["run_id"])
    assert original.status == "succeeded"
    if hardlink:
        (root / "game/alias.md").hardlink_to(root / "game/README.md")
    repair = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": instruction}]},
            development_action="continue",
            development_id=original.development_id,
        ),
        "repair-readme",
    )
    await driver.execute(await runs.claim("repair-readme"))
    return root, original, await runs.get(repair.body["run_id"])


@pytest.mark.parametrize(
    "instruction",
    [
        "Only correct README to say 400 units (about 160 seconds); leave code unchanged.",
        "\u53ea\u4fee\u6b63\u521a\u624d\u6e38\u620f README \u7684\u8ba1\u65f6\u8bf4\u660e\uff0c"
        "\u4fdd\u6301\u6e38\u620f\u4ee3\u7801\u4e0d\u53d8\u3002",
    ],
)
async def test_unique_readme_reference_narrows_scope_without_replaying_prior_writes(
    execution, tmp_path, instruction
):
    runs, *_ = execution
    root, original, repair = await prepare_repair(execution, tmp_path, instruction)
    assert repair.status == "succeeded"
    assert repair.development_id == original.development_id
    assert (root / "game/README.md").read_text() == "400 units (about 160 seconds)"
    assert (root / "game/app.js").read_text() == "unchanged"
    assert len(await effect_rows(runs, original.id)) == 2
    assert len(await effect_rows(runs, repair.id)) == 1


@pytest.mark.parametrize(
    "instruction",
    [
        "Only correct README; leave code unchanged.",
        "\u53ea\u4fee\u6b63 README\uff0c\u4ee3\u7801\u4e0d\u53d8\u3002",
    ],
)
async def test_duplicate_readme_reference_waits_without_changing_either_file(
    execution, tmp_path, instruction
):
    root, _, repair = await prepare_repair(execution, tmp_path, instruction, duplicate=True)
    assert repair.status == "waiting_input"
    assert (root / "game/README.md").read_text() == "400 seconds"
    assert (root / "game/other/README.md").read_text() == "another document"
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
        RunCollectionService,
    )

    runs, *_ = execution
    page = await RunCollectionService(runs.database).page(
        repair.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    question = next(item for item in page.items if item["status"] == "pending")
    assert question["prompt"].startswith("Please" if instruction.isascii() else "\u8bf7")


async def test_hardlinked_reference_cannot_supply_implicit_write_scope(execution, tmp_path):
    root, _, repair = await prepare_repair(
        execution, tmp_path, "Only correct README; leave code unchanged.", hardlink=True
    )
    assert repair.status == "waiting_input"
    assert (root / "game/README.md").read_text() == "400 seconds"
    assert (root / "game/alias.md").read_text() == "400 seconds"
