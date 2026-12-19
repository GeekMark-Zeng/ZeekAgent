"""Task scope is enforced even when the executing model ignores user restrictions."""

import json

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream, workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream, with_steering
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest
from zeekagent.domain.runs import TurnCreate


def scope_decision(
    action="restrict", *, evidence="", allow=None, deny=None, release_ids=None, question=""
):
    value = decision(intent="question")
    value["task_constraint"] = {
        "action": action,
        "evidence": evidence,
        "write_scope": {"allow": allow or [], "deny": deny or []}
        if action == "restrict" or allow is not None
        else None,
        "release_ids": release_ids or [],
        "question": question,
    }
    return value


def is_scope_request(payload):
    return "task_constraint" in json.dumps(payload.get("response_format", payload.get("tools")))


async def test_scope_analysis_distinguishes_workspace_label_from_relative_target(
    execution, tmp_path
):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    instruction = "In project, create atlas-board as an offline task board."
    calls = 0

    async def respond(payload):
        nonlocal calls
        if is_scope_request(payload):
            context = "\n".join(str(item.get("content", "")) for item in payload["messages"])
            # Model fixtures must receive the same authoritative root information as a provider.
            has_workspace = '"display_name":"project"' in context
            return json_stream(
                scope_decision(
                    evidence=instruction,
                    allow=[
                        {
                            "kind": "subtree",
                            "path": "atlas-board" if has_workspace else "project/atlas-board",
                            "operations": ["create", "write"],
                        }
                    ],
                )
            )
        calls += 1
        if calls == 1:
            return tool_stream(
                [
                    ("write_file", {"path": "atlas-board/index.html", "content": "board"}),
                    ("write_file", {"path": "outside.txt", "content": "forbidden"}),
                ]
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": instruction}]}),
        "workspace-relative-scope",
    )
    await driver.execute(await runs.claim("scope-test"))

    assert (await runs.get(accepted.body["run_id"])).status == "succeeded"
    assert (root / "atlas-board/index.html").read_text() == "board"
    assert not (root / "outside.txt").exists()


@pytest.mark.parametrize("can_revise", [False, True])
async def test_task_created_files_need_explicit_write_scope(execution, tmp_path, can_revise):
    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    protected = root / "existing.txt"
    protected.write_text("original", encoding="utf-8")
    instruction = "Implement new-project, preserving existing.txt."
    calls = 0

    async def respond(payload):
        nonlocal calls
        if is_scope_request(payload):
            return json_stream(
                scope_decision(
                    evidence=instruction,
                    allow=[
                        {
                            "kind": "subtree",
                            "path": "new-project",
                            "operations": ["create", "write"] if can_revise else ["create"],
                        }
                    ],
                    deny=[{"kind": "file", "path": "existing.txt"}],
                )
            )
        calls += 1
        if calls == 1:
            return tool_stream(
                [("write_file", {"path": "new-project/main.js", "content": "initial"})]
            )
        if calls == 2:
            return tool_stream(
                [
                    (
                        "edit_file",
                        {
                            "path": "new-project/main.js",
                            "expected_digest": content_digest(b"initial"),
                            "edits": [{"old_text": "initial", "new_text": "corrected"}],
                        },
                    ),
                    (
                        "write_file",
                        {
                            "path": "existing.txt",
                            "content": "forbidden",
                            "expected_digest": content_digest(b"original"),
                        },
                    ),
                ]
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": instruction}]}),
        "task-created-revision",
    )
    await driver.execute(await runs.claim("scope-test"))
    assert (await runs.get(accepted.body["run_id"])).status == "succeeded"
    assert (root / "new-project/main.js").read_text() == ("corrected" if can_revise else "initial")
    assert protected.read_text(encoding="utf-8") == "original"


async def test_readonly_scope_allows_skill_activation_without_granting_writes(execution, tmp_path):
    from tests.runtime.test_file_tools import messages
    from tests.runtime.test_skills import create_skill, system_text

    runs, driver, _, requests, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    _, skill = await create_skill(driver)
    text = "Explain the example skill. Do not create or modify files."
    calls = 0

    async def respond(payload):
        nonlocal calls
        if is_scope_request(payload):
            return json_stream(scope_decision(evidence="Do not create or modify files."))
        calls += 1
        if calls == 1:
            return tool_stream([("use_skill", {"name": skill["id"]})])
        if calls == 2:
            return tool_stream([("write_file", {"path": "forbidden.txt", "content": "bad"})])
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": text}]}),
        "readonly-skill",
    )
    await driver.execute(await runs.claim("scope-test"))

    assert (await runs.get(accepted.body["run_id"])).status == "succeeded"
    tool_messages = [item for item in await messages(runs, session) if item["role"] == "tool"]
    assert tool_messages[0]["content_blocks"][0]["data"]["status"] == "success"
    assert "amber invariant" in system_text(requests[-1])
    assert tool_messages[1]["content_blocks"][0]["data"]["status"] == "error"
    assert not (root / "forbidden.txt").exists()


async def test_discussion_cannot_write_even_when_model_ignores_scope(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)

    async def respond(payload):
        if len(requests) == 1:
            result = decision(intent="question")
            if "task_constraint" in json.dumps(
                payload.get("response_format", payload.get("tools"))
            ):
                result["task_constraint"] = {
                    "action": "restrict",
                    "evidence": "Do not create or modify files.",
                    "write_scope": {"allow": [], "deny": []},
                    "release_ids": [],
                    "question": "",
                }
            return json_stream(result)
        if len(requests) == 2:
            return tool_stream([("write_file", {"path": "forbidden.txt", "content": "bad"})])
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={
                "content_blocks": [
                    {
                        "type": "text",
                        "text": "Discuss the design only. Do not create or modify files.",
                    }
                ]
            }
        ),
        "discussion-scope",
    )
    await driver.execute(await runs.claim("scope-test"))
    assert not (root / "forbidden.txt").exists()
    assert (await runs.get(accepted.body["run_id"])).status == "succeeded"


@pytest.mark.parametrize("pipeline", [{}, {"enabled": False}, {"intent": "off"}])
async def test_directory_scope_enforces_exclusions_even_when_intent_is_disabled(
    execution,
    tmp_path,
    pipeline,
):
    runs, driver, _, requests, config_path, config = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    config["settings"]["pipeline"] = pipeline
    config_path.write_text(json.dumps(config))
    calls = 0
    text = "Only create files in src/ui, excluding src/ui/generated."

    async def respond(payload):
        nonlocal calls
        if is_scope_request(payload):
            return json_stream(
                scope_decision(
                    evidence=text,
                    allow=[
                        {"kind": "subtree", "path": "src/ui", "operations": ["create", "write"]}
                    ],
                    deny=[{"kind": "subtree", "path": "src/ui/generated"}],
                )
            )
        calls += 1
        if calls == 1:
            return tool_stream(
                [
                    ("write_file", {"path": path, "content": "result"})
                    for path in (
                        "src/ui/new.ts",
                        "src/ui/generated/forbidden.ts",
                        "src/ui-backup/out.ts",
                    )
                ]
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session, TurnCreate(input={"content_blocks": [{"type": "text", "text": text}]}), "directory"
    )
    await driver.execute(await runs.claim("scope-test"))
    assert (await runs.get(accepted.body["run_id"])).status == "succeeded"
    assert (root / "src/ui/new.ts").read_text() == "result"
    assert not (root / "src/ui/generated/forbidden.ts").exists()
    assert not (root / "src/ui-backup/out.ts").exists()
    assert sum(is_scope_request(item) for item in requests) == 1


async def answer_scope_question(runs, driver, run, text):
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_collections import (
        RunCollectionService,
    )
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
        RunContinuationService,
    )
    from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
        RunInputService,
    )
    from zeekagent.domain.runs import RunInputCreate

    questions = await RunCollectionService(runs.database).page(
        run.id,
        "questions",
        limit=50,
        cursor=None,
        snapshot_cursor=None,
    )
    pending = [item for item in questions.items if item["status"] == "pending"]
    assert len(pending) == 1
    current = await runs.get(run.id)
    await RunInputService(runs.database).submit(
        run.id,
        RunInputCreate(
            kind="answer",
            question_id=pending[0]["id"],
            expected_generation=current.generation,
            input={"content_blocks": [{"type": "text", "text": text}]},
        ),
        current.version,
        "scope-answer:" + text,
    )
    await RunContinuationService(runs, driver.connections.saver).queue_answered(run.id)


async def test_ambiguous_scope_waits_and_exact_answer_resumes_same_run(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    analyses = calls = 0

    async def respond(payload):
        nonlocal analyses, calls
        if is_scope_request(payload):
            analyses += 1
            if analyses == 1:
                return json_stream(scope_decision("clarify", question="Which frontend directory?"))
            return json_stream(
                scope_decision(
                    evidence="Only create src/ui/result.ts.",
                    allow=[{"kind": "file", "path": "src/ui/result.ts", "operations": ["create"]}],
                )
            )
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "src/ui/result.ts", "content": "done"})])
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Only edit the frontend."}]}),
        "ambiguous",
    )
    await driver.execute(await runs.claim("scope-test"))
    paused = await runs.get(accepted.body["run_id"])
    assert paused.status == "waiting_input"
    assert calls == 0 and not (root / "src").exists()
    await answer_scope_question(runs, driver, paused, "Only create src/ui/result.ts.")
    await driver.execute(await runs.claim("scope-resume"))
    final = await runs.get(paused.id)
    assert final.status == "succeeded"
    assert final.generation == paused.generation
    assert (root / "src/ui/result.ts").read_text() == "done"
    assert analyses == 2


async def test_model_cannot_open_a_parent_inferred_from_a_longer_user_path(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)

    async def respond(payload):
        assert is_scope_request(payload)
        return json_stream(
            scope_decision(
                evidence="Only create in src/ui-backup.",
                allow=[{"kind": "subtree", "path": "src/ui", "operations": ["create"]}],
            )
        )

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "Only create in src/ui-backup."}]}
        ),
        "ambiguous-parent",
    )
    await driver.execute(await runs.claim("scope-test"))
    assert (await runs.get(accepted.body["run_id"])).status == "waiting_input"
    assert len(requests) == 1 and not (root / "src").exists()


async def test_directory_exclusion_cannot_be_misclassified_as_one_file(execution, tmp_path):
    runs, driver, _, requests, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    (root / "src/ui/generated").mkdir(parents=True)
    instruction = "Create in src/ui but do not change src/ui/generated."

    async def respond(payload):
        if is_scope_request(payload):
            return json_stream(
                scope_decision(
                    evidence=instruction,
                    allow=[{"kind": "subtree", "path": "src/ui", "operations": ["create"]}],
                    deny=[{"kind": "file", "path": "src/ui/generated"}],
                )
            )
        if len(requests) == 2:
            return tool_stream(
                [("write_file", {"path": "src/ui/generated/out.ts", "content": "bad"})]
            )
        return chat_stream()

    transport(execution, respond)
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": instruction}]}),
        "wrong-path-kind",
    )
    await driver.execute(await runs.claim("scope-kind"))
    assert not (root / "src/ui/generated/out.ts").exists()
    assert (await runs.get(accepted.body["run_id"])).status == "waiting_input"


async def test_tighten_and_release_preserve_progress_without_replaying_effects(execution, tmp_path):
    from tests.runtime.test_driver import accept
    from tests.runtime.test_file_mutations import effect_rows
    from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
        RunInputService,
    )
    from zeekagent.adapters.storage.internal.persistence.task_constraints import (
        read_scope,
        scope_id,
    )
    from zeekagent.domain.runs import RunInputCreate

    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    accepted = await accept(runs, session)
    calls = analyses = 0

    async def respond(payload):
        nonlocal calls, analyses
        if is_scope_request(payload):
            analyses += 1
            if analyses == 1:
                return json_stream(
                    with_steering(payload, scope_decision(evidence="Do not modify files now."))
                )
            async with runs.database.engine.connect() as connection:
                scope = await read_scope(connection, scope_id(accepted))
            return json_stream(
                scope_decision(
                    "release",
                    evidence="Now allow creation of after.txt.",
                    release_ids=[item.id for item in scope.restrictions],
                    allow=[{"kind": "file", "path": "after.txt", "operations": ["create"]}],
                )
            )
        calls += 1
        if calls == 1:
            return tool_stream([("write_file", {"path": "before.txt", "content": "retained"})])
        if calls == 2:
            current = await runs.get(accepted.id)
            await RunInputService(runs.database).submit(
                current.id,
                RunInputCreate(
                    kind="steer",
                    expected_generation=current.generation,
                    input={
                        "content_blocks": [{"type": "text", "text": "Do not modify files now."}]
                    },
                ),
                current.version,
                "tighten",
            )
            return tool_stream([("write_file", {"path": "stale.txt", "content": "forbidden"})])
        if calls == 3:
            return tool_stream([("ask_user", {"prompt": "Continue discussion or reopen a file?"})])
        if calls == 4:
            assert (root / "before.txt").read_text() == "retained"
            return tool_stream([("write_file", {"path": "after.txt", "content": "resumed"})])
        return chat_stream()

    transport(execution, respond)
    await driver.execute(await runs.claim("scope-main"))
    paused = await runs.get(accepted.id)
    assert paused.status == "waiting_input"
    assert (root / "before.txt").read_text() == "retained"
    assert not (root / "stale.txt").exists()
    assert len(await effect_rows(runs, accepted.id)) == 1
    await answer_scope_question(runs, driver, paused, "Now allow creation of after.txt.")
    await driver.execute(await runs.claim("scope-main-resumed"))
    final = await runs.get(accepted.id)
    assert final.status == "succeeded", final.phases
    assert final.development_id == accepted.development_id
    assert (root / "after.txt").read_text() == "resumed"
    assert not (root / "stale.txt").exists()
    assert len(await effect_rows(runs, accepted.id)) == 2
