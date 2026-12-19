"""Saved user decisions retain user priority and explicit completion closes execution tools."""

import asyncio
import json
from pathlib import Path

import pytest

from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service
from tests.integration.test_models import chat_stream
from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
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


@pytest.mark.parametrize(
    "answer",
    [
        "Finish with this version.",
        "\u5c31\u6b64\u7ed3\u675f\uff0c\u5f53\u524d\u7248\u672c\u5373\u4ea4\u4ed8",
        pytest.param("\u5148\u8fd9\u6837\u7ed3\u675f\u5427", id="close-current-work"),
        pytest.param(
            "1. \u5c31\u6b64\u7ed3\u675f\uff0c\u5982\u5b9e\u8bb0\u5f55"
            "\u672a\u5b8c\u6210\u7684\u5e73\u53f0\u68c0\u67e5",
            id="numbered-finish-with-unverified-checks",
        ),
    ],
)
async def test_finish_answer_is_user_input_and_closes_further_tools(execution, answer):
    runs, driver, session, requests, *_ = execution
    business_requests = []

    async def respond(payload):
        if "task_constraint" in json.dumps(payload.get("response_format", {})):
            return json_stream(decision("question"))
        business_requests.append(payload)
        if len(business_requests) == 1:
            return tool_stream([("ask_user", {"prompt": "Finish or continue?"})])
        return chat_stream()

    transport(execution, respond)
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("ask"))
    run = await runs.get(accepted.id)
    assert run.status == "waiting_input"
    questions = await RunCollectionService(runs.database).page(
        run.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    await RunInputService(runs.database).submit(
        run.id,
        RunInputCreate(
            kind="answer",
            question_id=questions.items[0]["id"],
            expected_generation=run.generation,
            input={"content_blocks": [{"type": "text", "text": answer}]},
        ),
        run.version,
        "finish",
    )
    assert await RunContinuationService(runs, driver.connections.saver).queue_answered(run.id)
    await driver.execute(await runs.claim("finish"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert len(business_requests) == 2
    assert any(
        message["role"] == "user" and answer in json.dumps(message["content"], ensure_ascii=False)
        for message in requests[-1]["messages"]
    )
    assert not requests[-1].get("tools")
    assert "Do not start more work" in json.dumps(requests[-1]["messages"])


@pytest.mark.parametrize(
    "text",
    [
        'The file says "stop this task".',
        '"Finish with this version."',
        "Stop the animation and continue implementing the menu.",
        "Do not stop this task.",
        "\u4e0d\u8981\u7ed3\u675f\u5f53\u524d\u4efb\u52a1",
        "\u7ed3\u675f\u52a8\u753b\u540e\u7ee7\u7eed\u6e38\u620f",
        "1. \u4e0d\u8981\u5c31\u6b64\u7ed3\u675f\uff0c\u7ee7\u7eed\u4fee\u590d",
        "1. \u5c31\u6b64\u7ed3\u675f\uff0c\u7136\u540e\u7ee7\u7eed\u5199\u4ee3\u7801",
    ],
)
def test_partial_or_quoted_stop_phrases_do_not_end_the_task(text):
    from zeekagent.adapters.engines.langgraph.execution.internal.runtime.user_decisions import (
        explicit_completion,
    )

    assert not explicit_completion(text)


async def test_finish_guidance_interrupts_model_io_and_emits_only_the_closing_reply(
    running_service,
):
    _, client, probe, session = running_service
    probe.hold = True
    accepted = (await create_turn(client, session, "start")).json()
    async with asyncio.timeout(5):
        await probe.started.get()
    current = (await client.get(f"/api/v1/runs/{accepted['run_id']}")).json()
    probe.hold = False
    response = await client.post(
        f"/api/v1/runs/{current['id']}/inputs",
        json={
            "kind": "steer",
            "expected_generation": current["generation"],
            "input": {"content_blocks": [{"type": "text", "text": "Finish with this version."}]},
        },
        headers={"If-Match": f'"{current["version"]}"', "Idempotency-Key": "finish-active"},
    )
    assert response.status_code == 202
    ended = await wait_status(
        client, current["id"], {"succeeded", "failed", "recovery_required", "cancelled"}
    )
    assert ended["status"] == "succeeded"
    assert probe.streams[0].closed
    assert len(probe.requests) == 2
    assert not probe.requests[-1].get("tools")


@pytest.mark.parametrize("recover", [False, True], ids=["direct", "checkpoint-recovery"])
async def test_semantic_finish_steer_preserves_work_without_starting_verification(
    execution, tmp_path, recover
):
    from tests.runtime.test_file_mutations import effect_rows, services
    from tests.runtime.test_intent_pipeline import with_steering
    from tests.runtime.test_verification_graph import report
    from tests.runtime.test_verification_pipeline import configure, schema_name

    runs, driver, *_ = execution
    session = await configure(
        execution,
        tmp_path,
        checks=[{"name": "review", "stage": "review", "instructions": "Review app.py."}],
    )
    copy, *_ = await services(execution, session)
    accepted = await accept(runs, session)
    guidance = "Use saved evidence to close out the task; do not call any more tools."
    main_calls = review_calls = steering_calls = 0
    closing_requests = []
    fail_closing = recover

    async def respond(payload):
        nonlocal main_calls, review_calls, steering_calls
        if schema_name(payload) == "IntentDecision":
            value = with_steering(payload, decision("question"))
            if "steering" in value:
                steering_calls += 1
                value["steering"].update(
                    reply="I will close with saved work and disclose unfinished checks.",
                    objective="Report existing evidence without any further tools or checks.",
                )
                if '"finish_evidence"' in json.dumps(payload):
                    value["steering"]["finish_evidence"] = guidance
            return json_stream(value)
        if schema_name(payload) == "VerificationReport":
            review_calls += 1
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "app.py"})])
            return json_stream(report(dependencies=["app.py"]))
        main_calls += 1
        if main_calls == 1:
            return tool_stream([("write_file", {"path": "app.py", "content": "saved = True\n"})])
        if main_calls == 2:
            current = await runs.get(accepted.id)
            await RunInputService(runs.database).submit(
                current.id,
                RunInputCreate(
                    kind="steer",
                    expected_generation=current.generation,
                    input={"content_blocks": [{"type": "text", "text": guidance}]},
                ),
                current.version,
                "semantic-finish",
            )
        elif steering_calls:
            closing_requests.append(payload)
            if fail_closing:
                raise ValueError("Injected failure after the task-ending decision was admitted.")
        return chat_stream()

    transport(execution, respond)
    await driver.execute(await runs.claim("semantic-finish"))
    if recover:
        from tests.runtime.test_run_continuation import continuation

        failed = await runs.get(accepted.id)
        assert failed.status == "failed" and failed.checkpoint_sync == "confirmed"
        fail_closing = False
        await RunContinuationService(runs, driver.connections.saver).resume(
            failed.id, continuation(failed), failed.version, "recover-semantic-finish"
        )
        await driver.execute(await runs.claim("recover-semantic-finish"))
    final = await runs.get(accepted.id)
    assert final.status == "succeeded", final
    assert review_calls == 0, (
        "A semantic request to finish must not start a fresh verification child."
    )
    assert steering_calls == 1
    assert len(closing_requests) == (2 if recover else 1)
    assert all(not payload.get("tools") for payload in closing_requests)
    assert (Path(copy.root_path) / "app.py").read_bytes() == b"saved = True\n"
    assert len(await effect_rows(runs, accepted.id)) == 1
    assert final.checkpoint_sync == "confirmed"
    verification = next(phase for phase in final.phases if phase.phase == "verify")
    assert verification.status == "skipped" and "unverified" in verification.reason
    from zeekagent.adapters.engines.langgraph.execution.api.user_decisions import (
        guard_completion_tool,
    )
    from zeekagent.domain.errors import ServiceError

    with pytest.raises(ServiceError) as denied:
        await guard_completion_tool(runs.database, final, "write_file", "new-effect-after-finish")
    assert denied.value.status_code == 403


async def test_later_continue_supersedes_semantic_finish_without_replaying_prior_write(
    execution, tmp_path
):
    from tests.runtime.test_file_mutations import effect_rows
    from tests.runtime.test_file_tools import workspace_session
    from tests.runtime.test_intent_pipeline import with_steering
    from zeekagent.adapters.engines.langgraph.execution.api.user_decisions import latest_completion

    runs, driver, *_ = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    accepted = await accept(runs, session)
    finish = "Close out this task using saved evidence without further tool calls."
    resume = "Continue instead: create followup.txt and preserve note.txt."
    state = {
        "wrote_first": False,
        "finish_sent": False,
        "finish_admitted": False,
        "continue_sent": False,
        "continue_admitted": False,
        "wrote_followup": False,
    }

    async def submit(text, key):
        current = await runs.get(accepted.id)
        await RunInputService(runs.database).submit(
            current.id,
            RunInputCreate(
                kind="steer",
                expected_generation=current.generation,
                input={"content_blocks": [{"type": "text", "text": text}]},
            ),
            current.version,
            key,
        )

    async def respond(payload):
        if "Classify the user's current goal" in json.dumps(payload["messages"]):
            value = with_steering(payload, decision("question"))
            if "steering" in value:
                value["steering"]["change"] = "adjustment"
                if state["continue_sent"]:
                    state["continue_admitted"] = True
                    value["steering"]["objective"] = resume
                elif state["finish_sent"]:
                    state["finish_admitted"] = True
                    value["steering"].update(objective=finish, finish_evidence=finish)
            return json_stream(value)
        if not state["wrote_first"]:
            state["wrote_first"] = True
            return tool_stream([("write_file", {"path": "note.txt", "content": "retained"})])
        if not state["finish_sent"]:
            state["finish_sent"] = True
            await submit(finish, "finish-before-new-guidance")
        elif state["finish_admitted"] and not state["continue_sent"]:
            assert not payload.get("tools")
            state["continue_sent"] = True
            await submit(resume, "supersede-finish")
            assert await latest_completion(runs.database, await runs.get(accepted.id)) is None
        elif state["continue_admitted"] and not state["wrote_followup"]:
            assert payload.get("tools")
            state["wrote_followup"] = True
            return tool_stream([("write_file", {"path": "followup.txt", "content": "continued"})])
        return chat_stream()

    transport(execution, respond)
    await asyncio.wait_for(driver.execute(await runs.claim("superseded-finish")), 45)
    final = await runs.get(accepted.id)
    assert final.status == "succeeded", final
    assert state["continue_admitted"] and state["wrote_followup"]
    assert await latest_completion(runs.database, final) is None
    assert (root / "note.txt").read_bytes() == b"retained"
    assert (root / "followup.txt").read_bytes() == b"continued"
    assert len(await effect_rows(runs, accepted.id)) == 2


async def test_semantic_finish_drains_active_parent_and_child_without_restarting_child(
    execution, tmp_path
):
    from tests.runtime.test_file_mutations import effect_rows
    from tests.runtime.test_file_tools import workspace_session
    from tests.runtime.test_intent_pipeline import with_steering
    from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
        AgentTaskRepository,
    )

    runs, driver, _, _, path, document = execution
    root = tmp_path / "project"
    session = await workspace_session(execution, root)
    document["settings"]["pipeline"] = {"intent": "auto", "verification": {"enabled": False}}
    path.write_text(json.dumps(document))
    accepted = await accept(runs, session)
    guidance = "Keep the saved version and close out now using only existing evidence."
    child_started, parent_waiting, child_stopped = (asyncio.Event() for _ in range(3))
    child_calls = main_calls = 0

    async def respond(payload):
        nonlocal child_calls, main_calls
        if "Classify the user's current goal" in json.dumps(payload["messages"]):
            value = with_steering(payload, decision("question"))
            if "steering" in value:
                value["steering"].update(objective=guidance, finish_evidence=guidance)
            return json_stream(value)
        if "Do not assume access to the parent conversation" in str(payload["messages"][0]):
            child_calls += 1
            child_started.set()
            try:
                await asyncio.Event().wait()
            finally:
                child_stopped.set()
        main_calls += 1
        if main_calls == 1:
            return tool_stream(
                [
                    ("write_file", {"path": "note.txt", "content": "retained"}),
                    (
                        "start_agent_task",
                        {
                            "task": "Inspect the independent interface.",
                            "purpose": "analysis",
                            "acceptance_criteria": ["Return evidence and limits."],
                            "title": "observer",
                        },
                    ),
                ]
            )
        if main_calls == 2:
            await child_started.wait()
            parent_waiting.set()
            await asyncio.Event().wait()
        assert main_calls == 3 and not payload.get("tools")
        return chat_stream()

    transport(execution, respond)
    running = asyncio.create_task(driver.execute(await runs.claim("finish-active-work")))
    try:
        await asyncio.wait_for(parent_waiting.wait(), 15)
        current = await runs.get(accepted.id)
        await RunInputService(runs.database).submit(
            current.id,
            RunInputCreate(
                kind="steer",
                expected_generation=current.generation,
                input={"content_blocks": [{"type": "text", "text": guidance}]},
            ),
            current.version,
            "finish-active-work",
        )
        await asyncio.wait_for(asyncio.shield(running), 15)
        resumed = await runs.claim("finish-settled-work")
        if resumed is not None:
            await asyncio.wait_for(driver.execute(resumed), 15)
    finally:
        if not running.done():
            running.cancel()
            await asyncio.gather(running, return_exceptions=True)
    final = await runs.get(accepted.id)
    assert final.status == "succeeded" and final.checkpoint_sync == "confirmed", final
    assert child_stopped.is_set() and child_calls == 1
    assert (root / "note.txt").read_bytes() == b"retained"
    assert len(await effect_rows(runs, accepted.id)) == 1
    children = await AgentTaskRepository(runs.database, final.development_id).list()
    assert all(
        child.status not in {"queued", "running", "cancelling", "accepted"} for child in children
    )


async def test_numbered_finish_answer_does_not_restart_a_background_child(execution, tmp_path):
    from tests.runtime.test_file_tools import workspace_session
    from zeekagent.adapters.storage.internal.persistence.agent_task_repository import (
        AgentTaskRepository,
    )

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "stop-project")
    accepted = await accept(runs, session)
    started = asyncio.Event()
    child_calls = parent_calls = 0

    async def respond(payload):
        nonlocal child_calls, parent_calls
        if "Do not assume access to the parent conversation" in str(payload["messages"][0]):
            child_calls += 1
            started.set()
            await asyncio.Event().wait()
        parent_calls += 1
        if parent_calls == 1:
            return tool_stream(
                [
                    (
                        "start_agent_task",
                        {
                            "task": "Inspect the independent interface.",
                            "acceptance_criteria": ["Return evidence."],
                            "title": "researcher",
                            "purpose": "analysis",
                        },
                    )
                ]
            )
        if parent_calls == 2:
            await asyncio.wait_for(started.wait(), 5)
            return tool_stream([("ask_user", {"prompt": "Finish with incomplete checks?"})])
        assert parent_calls == 3
        assert not payload.get("tools")
        return chat_stream()

    transport(execution, respond)
    await asyncio.wait_for(driver.execute(await runs.claim("ask-background")), 20)
    run = await runs.get(accepted.id)
    assert run.status == "waiting_input"
    questions = await RunCollectionService(runs.database).page(
        run.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )
    await RunInputService(runs.database).submit(
        run.id,
        RunInputCreate(
            kind="answer",
            question_id=questions.items[0]["id"],
            expected_generation=run.generation,
            input={
                "content_blocks": [
                    {
                        "type": "text",
                        "text": "1. \u5c31\u6b64\u7ed3\u675f\uff0c\u5982\u5b9e\u8bb0\u5f55"
                        "\u672a\u5b8c\u6210\u7684\u5e73\u53f0\u68c0\u67e5",
                    }
                ]
            },
        ),
        run.version,
        "finish-background",
    )
    assert await RunContinuationService(runs, driver.connections.saver).queue_answered(run.id)
    await asyncio.wait_for(driver.execute(await runs.claim("finish-background")), 20)
    assert (await runs.get(run.id)).status == "succeeded"
    children = await AgentTaskRepository(runs.database, run.development_id).list()
    assert all(
        child.status not in {"queued", "running", "cancelling", "accepted"} for child in children
    )
    assert child_calls == 1
    assert parent_calls == 3
