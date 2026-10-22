"""Verification decisions keep the saved question when diagnostic wording changes."""

import pytest

from tests.runtime.test_delegation import transport
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_intent_pipeline import decision, json_stream
from tests.runtime.test_run_continuation import continuation
from tests.runtime.test_verification_graph import report
from tests.runtime.test_verification_pipeline import configure, schema_name, start
from tests.runtime.test_workflow_delivery import reply, text_history, workflow_view
from zeekagent.application.history import HistoryService
from zeekagent.application.run_collections import RunCollectionService
from zeekagent.application.run_continuations import RunContinuationService
from zeekagent.application.run_inputs import RunInputService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import RunInputCreate
from zeekagent.runtime.human_tools import prepare_question
from zeekagent.runtime.verification_stage import VerificationStage


async def questions(runs, run):
    return await RunCollectionService(runs.database).page(
        run.id, "questions", limit=50, cursor=None, snapshot_cursor=None
    )


@pytest.mark.parametrize("recover_failure", [False, True])
async def test_saved_finish_answer_survives_updated_diagnostics_without_replaying_work(
    execution, tmp_path, monkeypatch, recover_failure
):
    session = await configure(
        execution,
        tmp_path,
        checks=[{"name": "review", "stage": "review", "instructions": "Inspect the guide."}],
        max_repairs=0,
    )
    calls = []
    display = {"reason": "Old diagnostic summary.", "fail": False}
    original_pause = VerificationStage.pause

    async def versioned_pause(self, state, reason):
        if display["fail"]:
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The stable question changed.", 409)
        return await original_pause(self, state, display["reason"])

    monkeypatch.setattr(VerificationStage, "pause", versioned_pause)

    async def respond(payload):
        if schema_name(payload) == "IntentDecision":
            return json_stream(decision())
        calls.append(payload)
        if len(calls) == 1:
            return tool_stream([("write_file", {"path": "guide.md", "content": "Saved guide."})])
        if schema_name(payload) == "VerificationReport":
            if not any(message["role"] == "tool" for message in payload["messages"]):
                return tool_stream([("read_file", {"path": "guide.md"})])
            return json_stream(
                {
                    **report("blocked", dependencies=["guide.md"]),
                    "findings": ["A real narrow viewport check needs browser access."],
                }
            )
        if len(calls) == 2:
            return reply("The saved guide is ready for verification.")
        assert workflow_view(payload)["verification_status"] == "incomplete"
        assert not payload.get("tools")
        return reply("The guide is saved; browser verification remains incomplete.")

    transport(execution, respond)
    runs, driver, *_ = execution
    waiting = await start(execution, session)
    assert waiting.status == "waiting_input", waiting.reason
    (question,) = (await questions(runs, waiting)).items
    assert question["prompt"].startswith(display["reason"])
    saved_messages = await HistoryService(runs.database).list_messages(
        session, role="assistant", limit=100, cursor=None, snapshot_cursor=None
    )
    round_results = [
        item
        for item in saved_messages.items
        if any(
            (block.get("data") or {}).get("kind") == "verification_round_result"
            for block in item["content_blocks"]
        )
    ]
    assert len(round_results) == 1
    assert round_results[0]["content_blocks"][0]["data"]["question_id"] == question["id"]
    assert len(calls) == 4
    answer = "Finish with the recorded limitations"
    await RunInputService(runs.database).submit(
        waiting.id,
        RunInputCreate(
            kind="answer",
            question_id=question["id"],
            expected_generation=waiting.generation,
            input={"content_blocks": [{"type": "text", "text": answer}]},
        ),
        waiting.version,
        "finish-with-limitations",
    )
    continuations = RunContinuationService(runs, driver.connections.saver)
    assert await continuations.queue_answered(waiting.id)
    if recover_failure:
        display["fail"] = True
        await driver.execute(await runs.claim("old-failed-resume"))
        failed = await runs.get(waiting.id)
        assert failed.status == "failed" and failed.reason == "The stable question changed."
        assert len(calls) == 4
        await continuations.resume(
            failed.id, continuation(failed), failed.version, "recover-saved-answer"
        )
    display.update(reason="New diagnostic wording with the same missing check.", fail=False)
    await driver.execute(await runs.claim("finish-after-update"))
    completed = await runs.get(waiting.id)
    if recover_failure and completed.status == "waiting_input":
        # A failed native task first reconstructs its inner interrupt. The normal
        # dispatcher then claims its automatically queued, already-answered wait.
        assert len(calls) == 4
        claimed = await runs.claim("recover-answered-interrupt")
        assert claimed is not None
        await driver.execute(claimed)
        completed = await runs.get(waiting.id)
    assert completed.status == "succeeded", completed.reason
    assert completed.generation == waiting.generation
    saved_messages = await HistoryService(runs.database).list_messages(
        session, role="assistant", limit=100, cursor=None, snapshot_cursor=None
    )
    assert (
        sum(
            any(
                (block.get("data") or {}).get("kind") == "verification_round_result"
                for block in item["content_blocks"]
            )
            for item in saved_messages.items
        )
        == 1
    )
    assert next(phase for phase in completed.phases if phase.phase == "verify").status == "failed"
    assert len(calls) == 5
    (saved,) = (await questions(runs, completed)).items
    assert (saved["id"], saved["status"], saved["prompt"]) == (
        question["id"],
        "answered",
        question["prompt"],
    )
    assert (tmp_path / "project" / "guide.md").read_text() == "Saved guide."
    tools = await HistoryService(runs.database).list_messages(
        session, role="tool", limit=100, cursor=None, snapshot_cursor=None
    )
    assert (
        sum(
            block.get("tool_name") == "write_file"
            for item in tools.items
            for block in item["content_blocks"]
        )
        == 1
    )
    assert (await text_history(execution, session)).count(
        "The guide is saved; browser verification remains incomplete."
    ) == 1
    assert any(
        answer in str(item["content"]) for item in calls[-1]["messages"] if item["role"] == "user"
    )


@pytest.mark.parametrize("change", ["model_prompt", "ordinary_prompt", "decision_kind", "options"])
async def test_question_reuse_still_rejects_changed_choices_and_authorization_prompts(
    execution, change
):
    runs, _, session, *_ = execution
    await accept(runs, session)
    run = await runs.claim("question-identity")
    inputs = RunInputService(runs.database)
    original_kind = (
        None
        if change == "model_prompt"
        else "task_constraint"
        if change == "ordinary_prompt"
        else "verification_incomplete"
    )
    arguments = {
        "prompt": "Original question.",
        "options": ["Finish with the recorded limitations"],
    }
    identifier = await prepare_question(
        inputs, run.id, run.generation, "stable-question", arguments, decision_kind=original_kind
    )
    updated = {
        **arguments,
        "prompt": "Changed explanation.",
        **({"options": ["Continue development"]} if change == "options" else {}),
    }
    with pytest.raises(ServiceError) as error:
        await prepare_question(
            inputs,
            run.id,
            run.generation,
            "stable-question",
            updated,
            decision_kind="task_constraint" if change == "decision_kind" else original_kind,
        )
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    (saved,) = (await questions(runs, run)).items
    assert saved["id"] == identifier and saved["prompt"] == arguments["prompt"]
    assert saved["status"] == "pending"
