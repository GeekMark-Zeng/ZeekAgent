"""Steering is interpreted by the main model before a durable natural reply is published."""

import asyncio
import json

import pytest

from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from tests.runtime.test_intent_pipeline import decision, json_stream
from zeekagent.adapters.engines.langgraph.execution.internal.application.run_inputs import (
    RunInputService,
)
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.domain.runs import RunInputCreate, TurnCreate


async def test_steer_interrupts_pure_generation_without_replaying_completed_write(
    execution, tmp_path
):
    from tests.runtime.test_driver import accept
    from tests.runtime.test_file_mutations import effect_rows
    from tests.runtime.test_file_tools import tool_stream

    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    accepted = await accept(runs, session)
    active = await runs.claim("steer-inflight-model")
    generating, cancelled = asyncio.Event(), asyncio.Event()
    count = 0

    async def respond(payload):
        nonlocal count
        if "Classify the user's current goal" in json.dumps(payload["messages"]):
            return json_stream({**decision("question"), "steering": understanding()})
        count += 1
        if count == 1:
            return tool_stream([("write_file", {"path": "note.txt", "content": "saved"})])
        if count == 2:
            generating.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()
        return chat_stream()

    transport(execution, respond)
    task = asyncio.create_task(driver.execute(active))
    await asyncio.wait_for(generating.wait(), 10)
    current = await runs.get(active.id)
    await RunInputService(runs.database).submit(
        active.id,
        RunInputCreate(
            kind="steer",
            expected_generation=active.generation,
            input={
                "content_blocks": [{"type": "text", "text": "Explain keyboard controls instead."}]
            },
        ),
        current.version,
        "replace-while-generating",
    )
    try:
        await asyncio.wait_for(asyncio.shield(task), 5)
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    assert cancelled.is_set()
    assert len(await effect_rows(runs, accepted.id)) == 1
    assert (root / "note.txt").read_text() == "saved"
    assert (await runs.get(active.id)).status != "failed"
    resumed = await runs.claim("continue-guidance")
    if resumed is not None:
        await driver.execute(resumed)
    assert (await runs.get(active.id)).status == "succeeded"
    assert len(await effect_rows(runs, accepted.id)) == 1


def understanding(**changes):
    return {
        "reply": "I will keep this read-only and explain the revised keyboard controls.",
        "change": "adjustment",
        "objective": "Explain keyboard controls without modifying files.",
        "acceptance_criteria": ["Explain the keyboard controls", "Do not modify files"],
        "superseded_decisions": ["The earlier mouse-only explanation"],
        "affected_task_ids": [],
        **changes,
    }


async def test_saved_steering_gets_one_model_authored_reply_before_execution(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await runs.create_turn(
        session,
        TurnCreate(input={"content_blocks": [{"type": "text", "text": "Explain mouse controls."}]}),
        "original",
    )
    active = await runs.claim("steering-understanding")
    await RunInputService(runs.database).submit(
        active.id,
        RunInputCreate(
            kind="steer",
            expected_generation=active.generation,
            input={
                "content_blocks": [{"type": "text", "text": "Explain keyboard controls instead."}]
            },
        ),
        active.version,
        "replacement",
    )
    calls = 0
    reply = understanding()

    async def respond(payload):
        nonlocal calls
        calls += 1
        if "Classify the user's current goal" in json.dumps(payload["messages"]):
            return json_stream({**decision("question"), "steering": reply})
        history = await HistoryService(runs.database).list_messages(
            session,
            role="assistant",
            invocation_id=None,
            limit=50,
            cursor=None,
            snapshot_cursor=None,
        )
        replies = [
            item
            for item in history.items
            if any(block.get("text") == reply["reply"] for block in item["content_blocks"])
        ]
        assert len(replies) == 1
        assert reply["objective"] in json.dumps(payload["messages"])
        return chat_stream()

    transport(execution, respond)
    await driver.execute(active)
    final = await runs.get(accepted.body["run_id"])
    assert final.status == "succeeded", final
    assert calls == 2


async def test_checkpoint_resume_keeps_one_interpretation_and_does_not_replay_the_write(
    execution,
    tmp_path,
):
    from tests.runtime.test_driver import accept
    from tests.runtime.test_file_mutations import effect_rows
    from tests.runtime.test_file_tools import tool_stream
    from tests.runtime.test_run_continuation import continuation
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
        RunContinuationService,
    )

    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    accepted = await accept(runs, session)
    active = await runs.claim("reply-recovery")
    await RunInputService(runs.database).submit(
        active.id,
        RunInputCreate(
            kind="steer",
            expected_generation=active.generation,
            input={"content_blocks": [{"type": "text", "text": "Create note.txt and explain it."}]},
        ),
        active.version,
        "note-guidance",
    )
    classified = execution_calls = 0
    fail = True
    reply = understanding(
        reply="I will save the note and then explain its contents.",
        objective="Create note.txt and explain it.",
    )

    async def respond(payload):
        nonlocal classified, execution_calls
        if "Classify the user's current goal" in json.dumps(payload["messages"]):
            classified += 1
            return json_stream({**decision("question"), "steering": reply})
        execution_calls += 1
        if execution_calls == 1:
            return tool_stream([("write_file", {"path": "note.txt", "content": "retained"})])
        if fail:
            raise ValueError("Injected model failure after a completed write")
        return chat_stream()

    transport(execution, respond)
    await driver.execute(active)
    failed = await runs.get(accepted.id)
    assert failed.status == "failed" and failed.checkpoint_sync == "confirmed"
    assert (root / "note.txt").read_text() == "retained"
    fail = False
    await RunContinuationService(runs, driver.connections.saver).resume(
        failed.id,
        continuation(failed),
        failed.version,
        "resume-note",
    )
    await driver.execute(await runs.claim("resumed-note"))
    final = await runs.get(accepted.id)
    assert final.status == "succeeded", final.phases
    assert classified == 1
    assert len(await effect_rows(runs, accepted.id)) == 1
    history = await HistoryService(runs.database).list_messages(
        session,
        role="assistant",
        invocation_id=None,
        limit=50,
        cursor=None,
        snapshot_cursor=None,
    )
    assert (
        sum(
            block.get("text") == reply["reply"]
            for item in history.items
            for block in item["content_blocks"]
        )
        == 1
    )


async def test_reply_only_steering_in_a_later_run_does_not_restore_the_previous_objective(
    execution,
    tmp_path,
):
    from zeekagent.adapters.storage.internal.persistence.task_constraints import (
        read_scope,
        scope_id,
    )

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    assessment = understanding()

    async def respond(payload):
        if "Classify the user's current goal" in json.dumps(payload["messages"]):
            return json_stream({**decision("question"), "steering": assessment})
        return chat_stream()

    transport(execution, respond)
    previous = None
    for index in range(2):
        if index:
            assessment = understanding(
                change="response_only",
                objective="Explain scoring.",
                acceptance_criteria=["Describe how scores are calculated"],
                superseded_decisions=[],
                reply="I will keep the scoring explanation brief.",
            )
        accepted = await runs.create_turn(
            session,
            TurnCreate(
                input={"content_blocks": [{"type": "text", "text": assessment["objective"]}]},
                **(
                    {"development_action": "continue", "development_id": previous.development_id}
                    if previous
                    else {}
                ),
            ),
            f"objective-{index}",
        )
        active = await runs.claim(f"steer-{index}")
        await RunInputService(runs.database).submit(
            active.id,
            RunInputCreate(
                kind="steer",
                expected_generation=active.generation,
                input={"content_blocks": [{"type": "text", "text": "Keep the explanation brief."}]},
            ),
            active.version,
            f"brief-{index}",
        )
        await driver.execute(active)
        previous = await runs.get(accepted.body["run_id"])
        assert previous.status == "succeeded", previous.phases
    async with runs.database.engine.connect() as connection:
        scope = await read_scope(connection, scope_id(previous))
    assert scope.steering.assessment.objective == "Explain scoring."
    assert scope.acceptance_revision == 0


async def test_changed_acceptance_near_delivery_requires_fresh_review_without_rewriting(
    execution,
    tmp_path,
):
    from tests.runtime.test_driver import accept
    from tests.runtime.test_file_mutations import effect_rows
    from tests.runtime.test_file_tools import tool_stream
    from tests.runtime.test_verification_graph import report
    from tests.runtime.test_verification_pipeline import configure, schema_name

    runs, driver, *_ = execution
    session = await configure(
        execution,
        tmp_path,
        checks=[
            {
                "name": "review",
                "stage": "review",
                "instructions": "Review the current acceptance criteria.",
            }
        ],
    )
    accepted = await accept(runs, session)
    main_calls = 0
    reviews = []
    guided = False
    revised = understanding(change="replacement", objective="Review keyboard-only accessibility.")
    requirement = "Review the guide's usage instructions."

    async def respond(payload):
        nonlocal main_calls, guided
        if schema_name(payload) == "IntentDecision":
            return json_stream(
                {
                    **decision(),
                    **({"steering": revised} if guided else {}),
                    "acceptance_outcomes": [
                        {
                            "requirement": requirement,
                            "kind": "documentation",
                            "viewports": [],
                            "persistent": False,
                        }
                    ],
                }
            )
        if schema_name(payload) == "VerificationReport":
            if not any(message["role"] == "tool" for message in payload["messages"]):
                reviews.append(json.dumps(payload["messages"]))
                return tool_stream([("read_file", {"path": "guide.md"})])
            return json_stream(
                {
                    **report(dependencies=["guide.md"]),
                    "acceptance_items": [
                        {
                            "requirement": requirement,
                            "status": "passed",
                            "evidence_kind": "inspection",
                            "evidence": "Read the usage guide against the current instructions.",
                            "dependency_paths": ["guide.md"],
                            "process_ids": [],
                        }
                    ],
                }
            )
        main_calls += 1
        if main_calls == 1:
            return tool_stream(
                [("write_file", {"path": "guide.md", "content": "Use Tab to navigate controls."})]
            )
        if main_calls == 3:
            guided = True
            current = await runs.get(accepted.id)
            await RunInputService(runs.database).submit(
                current.id,
                RunInputCreate(
                    kind="steer",
                    expected_generation=current.generation,
                    input={"content_blocks": [{"type": "text", "text": revised["objective"]}]},
                ),
                current.version,
                "late-replacement",
            )
        return chat_stream()

    transport(execution, respond)
    await driver.execute(await runs.claim("late-guidance"))
    final = await runs.get(accepted.id)
    assert final.status == "succeeded", final.phases
    assert len(reviews) == 2
    assert revised["objective"] not in reviews[0]
    assert revised["objective"] in reviews[1]
    writes = [
        row
        for row in await effect_rows(runs, accepted.id)
        if row["normalized_action"].get("tool") == "write_file"
    ]
    assert len(writes) == 1


async def test_superseded_tasks_and_dependents_cannot_be_accepted_and_can_be_retired(
    execution,
    tmp_path,
):
    from tests.runtime.test_driver import accept
    from tests.runtime.test_file_tools import tool_stream
    from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
        AgentTaskRepository,
    )
    from zeekagent.adapters.storage.internal.persistence.task_constraints import (
        read_scope,
        scope_id,
    )
    from zeekagent.domain.agent_tasks import AgentTaskContract

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await accept(runs, session)
    active = await runs.claim("retire-guidance")
    repository = AgentTaskRepository(runs.database, active.development_id)
    contract = AgentTaskContract(
        title="Original analysis",
        task="Analyze mouse controls",
        purpose="analysis",
        acceptance_criteria=["Mouse controls explained"],
    )
    original = await repository.create("original", contract, active.id, active.generation)
    original = await repository.change(original.id, original.revision, status="accepted")
    dependent = await repository.create(
        "dependent",
        contract.model_copy(update={"depends_on": [original.id]}),
        active.id,
        active.generation,
    )
    dependent = await repository.change(dependent.id, dependent.revision, status="succeeded")
    unaffected = await repository.create("unrelated", contract, active.id, active.generation)
    unaffected = await repository.change(unaffected.id, unaffected.revision, status="accepted")
    await RunInputService(runs.database).submit(
        active.id,
        RunInputCreate(
            kind="steer",
            expected_generation=active.generation,
            input={"content_blocks": [{"type": "text", "text": "Drop the mouse-only analysis."}]},
        ),
        active.version,
        "drop-analysis",
    )
    main_calls = 0
    reply = understanding(change="replacement", affected_task_ids=[original.id])

    async def respond(payload):
        nonlocal main_calls
        if "Classify the user's current goal" in json.dumps(payload["messages"]):
            return json_stream({**decision("question"), "steering": reply})
        main_calls += 1
        if main_calls == 1:
            task = await repository.get(dependent.id)
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": task.id,
                            "expected_revision": task.revision,
                            "action": "accept",
                        },
                    )
                ]
            )
        if main_calls == 2:
            assert (await repository.get(dependent.id)).status == "succeeded"
            assert "outdated" in json.dumps(payload["messages"])
            tasks = [await repository.get(identifier) for identifier in (original.id, dependent.id)]
            return tool_stream(
                [
                    (
                        "reply_agent_task",
                        {
                            "task_id": task.id,
                            "expected_revision": task.revision,
                            "action": "retire",
                        },
                    )
                    for task in tasks
                ]
            )
        return chat_stream()

    transport(execution, respond)
    await driver.execute(active)
    final = await runs.get(accepted.id)
    assert final.status == "succeeded", final.phases
    for identifier in (original.id, dependent.id):
        retired = await repository.get(identifier)
        assert retired.retired and retired.status == "cancelled"
    assert await repository.get(unaffected.id) == unaffected
    async with runs.database.engine.connect() as connection:
        scope = await read_scope(connection, scope_id(final))
    assert set(scope.steering_tasks) == {original.id, dependent.id}


@pytest.mark.parametrize("invalid", ["missing", "foreign_task"])
async def test_invalid_interpretation_never_emits_an_ack_or_releases_execution(
    execution,
    tmp_path,
    invalid,
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    accepted = await runs.create_turn(
        session,
        TurnCreate(
            input={"content_blocks": [{"type": "text", "text": "Explain the game."}]},
        ),
        "explain",
    )
    active = await runs.claim("invalid-guidance")
    await RunInputService(runs.database).submit(
        active.id,
        RunInputCreate(
            kind="steer",
            expected_generation=active.generation,
            input={
                "content_blocks": [{"type": "text", "text": "Explain keyboard controls instead."}]
            },
        ),
        active.version,
        "bad-guidance",
    )
    calls = 0

    async def respond(payload):
        nonlocal calls
        calls += 1
        assert "Classify the user's current goal" in json.dumps(payload["messages"])
        return json_stream(
            {
                **decision("question"),
                **(
                    {"steering": understanding(affected_task_ids=["foreign-task"])}
                    if invalid == "foreign_task"
                    else {}
                ),
            }
        )

    transport(execution, respond)
    await driver.execute(active)
    final = await runs.get(accepted.body["run_id"])
    assert final.status == "failed"
    assert calls == 3
    history = await HistoryService(runs.database).list_messages(
        session,
        role="assistant",
        invocation_id=None,
        limit=50,
        cursor=None,
        snapshot_cursor=None,
    )
    assert not any(item["content_blocks"] for item in history.items)
