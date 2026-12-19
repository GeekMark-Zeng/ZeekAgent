"""Subagent SSE payloads describe invocation, task control, and durable message delivery."""

from types import SimpleNamespace

import pytest
from jsonschema import Draft202012Validator, ValidationError
from pydantic import TypeAdapter
from pydantic import ValidationError as ModelValidationError
from sqlalchemy import select

from tests.api.test_agent_task_controls import app as app
from tests.api.test_agent_task_controls import assigned as assigned
from tests.api.test_agent_task_controls import client as client
from tests.api.test_agent_task_controls import headers, message
from tests.compatibility.test_openapi_bundle import ENTRY, bundle, document
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_executor import TaskExecutor
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.persistence.agent_task_mailbox import AgentTaskMailbox
from zeekagent.adapters.storage.internal.persistence.event_log import EventScope
from zeekagent.adapters.storage.internal.persistence.tables import events
from zeekagent.domain.subagent_events import SubagentEventPayload


def validator():
    spec = bundle(document(ENTRY), ENTRY)
    return Draft202012Validator(
        {
            "$ref": "#/components/schemas/SubagentEvent",
            "components": spec["components"],
        },
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    )


async def test_invocation_event_has_its_own_discriminator_and_public_context_reference(
    app, assigned
):
    repository, task = assigned
    run = await app.state.runs.get(task.run_id)
    journal = ExecutionJournal(repository.database)
    parent = await journal.begin_invocation(run.id, run.generation, "main-event")
    child = await journal.begin_invocation(
        run.id,
        run.generation,
        "child-event",
        parent_id=parent.id,
        kind="subagent",
        agent_ref="builtin:researcher",
    )
    scope = EventScope(run_id=run.id)
    cursor = await app.state.events.start(scope, cursor=None, initial="tail")
    delegation = TaskExecutor(
        SimpleNamespace(),
        SimpleNamespace(configuration=SimpleNamespace(limits={}), journal=journal, run=run),
        SimpleNamespace(),
    )
    await delegation.event(child)
    batch = await app.state.events.read(scope, cursor)
    assert len(batch.events) == 1
    event = batch.events[0].model_dump(mode="json")
    validator().validate(event)
    assert event["payload"]["kind"] == "invocation"
    assert event["payload"]["parent_invocation_id"] == parent.id
    assert event["payload"]["context_url"] == f"/api/v1/invocations/{child.id}/context"
    assert TypeAdapter(SubagentEventPayload).validate_python(event["payload"]).kind == "invocation"


@pytest.mark.parametrize("action", ["message_queued", "message_delivered", "cancel_requested"])
async def test_task_control_events_match_public_contract_and_replay_once(
    app, client, assigned, action
):
    repository, task = assigned
    cursor = await app.state.events.start(
        EventScope(run_id=task.run_id), cursor=None, initial="tail"
    )
    if action == "cancel_requested":
        path = f"/api/v1/agent-tasks/{task.id}/cancel"
        body = {"expected_revision": task.revision, "expected_generation": task.generation}
    else:
        path = f"/api/v1/agent-tasks/{task.id}/messages"
        body = message(task)
    first = await client.post(path, json=body, headers=headers(task))
    assert first.status_code == 200, first.text
    repeat = await client.post(path, json=body, headers=headers(task))
    assert repeat.json() == first.json()
    if action == "message_delivered":
        mailbox = AgentTaskMailbox(repository)
        await mailbox.confirm(task.id, first.json()["sequence"], publish_event=True)
        await mailbox.confirm(task.id, first.json()["sequence"], publish_event=True)
    batch = await app.state.events.read(EventScope(run_id=task.run_id), cursor)
    selected = [
        event
        for event in batch.events
        if event.type == "subagent.event" and event.payload["action"] == action
    ]
    assert len(selected) == 1
    serialized = selected[0].model_dump(mode="json")
    validator().validate(serialized)
    payload = serialized["payload"]
    assert payload["kind"] == ("task" if action == "cancel_requested" else "message")
    assert payload["task_id"] == task.id and payload["development_id"] == task.development_id
    if action == "cancel_requested":
        assert payload["revision"] == task.revision + 1 and payload["status"] == "cancelling"
    else:
        assert payload["message_cursor"] == first.json()["sequence"]
        assert payload["message_id"] == (first.json()["id"] if action == "message_queued" else None)
        assert (await repository.get(task.id)).revision == task.revision
    async with repository.database.engine.connect() as connection:
        stored = await connection.scalar(
            select(events.c.payload_json).where(events.c.event_id == selected[0].event_id)
        )
    assert stored == payload


@pytest.mark.parametrize(
    "change",
    [
        {"kind": "unknown"},
        {"invocation_id": "wrong-branch"},
        {"message_cursor": 0},
        {"action": "cancel_requested"},
        {"message_id": "not-a-cumulative-cursor"},
        {"action": "message_queued", "message_id": None},
        {"kind": None},
    ],
)
def test_message_event_rejects_wrong_variant_fields_and_invalid_cursors(change):
    spec = bundle(document(ENTRY), ENTRY)
    check = Draft202012Validator(
        {"$ref": "#/components/schemas/SubagentEventPayload", "components": spec["components"]}
    )
    valid = {
        "kind": "message",
        "action": "message_delivered",
        "task_id": "task-one",
        "development_id": "development-one",
        "message_id": None,
        "message_cursor": 3,
    }
    check.validate(valid)
    runtime = TypeAdapter(SubagentEventPayload)
    runtime.validate_python(valid)
    with pytest.raises(ValidationError):
        check.validate({**valid, **change})
    with pytest.raises(ModelValidationError):
        runtime.validate_python({**valid, **change})
