"""User control requests survive bookkeeping updates and remain visible in history."""

import pytest

from tests.api.contracts import assert_design_schema
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.application.run_inputs import RunInputService
from zeekagent.application.run_snapshots import RunSnapshotService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import UserInput
from zeekagent.domain.runs import RunCancel, RunInputCreate
from zeekagent.persistence.event_log import EventLog, EventScope


async def test_stop_accepts_older_version_in_the_same_generation(execution):
    runs, _, session, *_ = execution
    accepted = await accept(runs, session)
    running = await runs.claim("stop-test")
    await runs.account_active_time(running.id, running.generation)
    result = await runs.cancel(
        running.id,
        RunCancel(expected_version=running.version, expected_generation=running.generation),
        running.version,
        "stop-after-clock-update",
    )
    assert result.body["run_id"] == accepted.id
    assert (await runs.get(accepted.id)).status == "cancelling"


async def test_stop_never_crosses_a_generation_boundary(execution):
    runs, _, session, *_ = execution
    accepted = await accept(runs, session)
    running = await runs.claim("stop-test")
    with pytest.raises(ServiceError) as error:
        await runs.cancel(
            running.id,
            RunCancel(expected_version=running.version, expected_generation=2),
            running.version,
            "wrong-generation",
        )
    assert error.value.code == ErrorCode.RUN_GENERATION_CONFLICT
    assert (await runs.get(accepted.id)).status == "running"


@pytest.mark.parametrize("decision_kind", [None, "verification_incomplete"])
async def test_answer_emits_a_visible_user_message_with_its_original_question(
    execution, decision_kind
):
    runs, _, session, *_ = execution
    accepted = await accept(runs, session)
    running = await runs.claim("question-test")
    service = RunInputService(runs.database)
    question = await service.request_question(
        running.id,
        running.generation,
        "Finish this version?",
        {
            **UserInput.model_json_schema(),
            **({"x-zeek-decision": decision_kind} if decision_kind else {}),
        },
        "test",
    )
    current = await runs.get(running.id)
    answer = await service.submit(
        running.id,
        RunInputCreate(
            kind="answer",
            question_id=question,
            expected_generation=current.generation,
            input={"content_blocks": [{"type": "text", "text": "Finish with this version."}]},
        ),
        current.version,
        "answer",
    )
    log, scope = EventLog(runs.database), EventScope(run_id=running.id)
    cursor = await log.start(scope, cursor=None, initial="tail")
    await service.boundary(running.id, running.generation)
    await service.boundary(running.id, running.generation)
    snapshot = await RunSnapshotService(runs.database).capture(accepted.id)
    replies = [message for message in snapshot.messages if answer.body["id"] in message.source_ids]
    assert len(replies) == 1
    reply = replies[0]
    assert reply.role == "user"
    assert reply.content_blocks[0].text == "Finish with this version."
    assert reply.content_blocks[0].data == {
        "kind": "question_answer",
        "question_id": question,
        "prompt": "Finish this version?",
        **({"decision_kind": decision_kind} if decision_kind else {}),
    }
    events = (await log.read(scope, cursor)).events
    for event in events:
        assert_design_schema("ServerEvent", event.model_dump(mode="json"))
    assert [
        event.payload["message_id"] for event in events if event.type == "message.completed"
    ] == [reply.id]
