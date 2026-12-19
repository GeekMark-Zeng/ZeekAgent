"""Goal controls are versioned task mutations, never model instructions or new runs."""

import pytest

from tests.api.test_agent_task_controls import assigned as assigned
from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_session_starts import start_service as start_service
from zeekagent.adapters.storage.api.execution import ExecutionJournal
from zeekagent.adapters.storage.api.run_repository import run_row
from zeekagent.adapters.storage.api.verification_policy import review_usage
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import PhaseSummary


async def control(client, task, action="on", revision=1, key="goal", **changes):
    return await client.post(
        "/api/v1/commands/execute",
        json={
            "name": "goal",
            "session_id": task.session_id
            if hasattr(task, "session_id")
            else changes.pop("session_id"),
            "args": {
                "development_id": task.development_id,
                "action": action,
                **(
                    {
                        "run_id": task.run_id,
                        "expected_generation": task.generation,
                        "expected_policy_revision": revision,
                    }
                    if action != "status"
                    else {}
                ),
                **changes,
            },
        },
        headers={"Idempotency-Key": key},
    )


async def session_for(app, task):
    async with app.state.connections.business.engine.connect() as connection:
        return (await run_row(connection, task.run_id))["session_id"]


async def test_goal_switch_preserves_execution_and_permissions_and_rejects_stale_control(
    app,
    client,
    assigned,
):
    repository, task = assigned
    session = await session_for(app, task)
    before = (await client.get(f"/api/v1/runs/{task.run_id}")).json()
    permissions = (await client.get(f"/api/v1/sessions/{session}")).json()["permission_level"]
    response = await control(client, task, session_id=session)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["policy"]["strategy"] == "goal"
    assert response.json()["data"]["policy"]["revision"] == 2
    assert (await control(client, task, session_id=session)).json() == response.json()
    stale = await control(client, task, "off", 1, "stale", session_id=session)
    assert stale.status_code == 412
    off = await control(client, task, "off", 2, "off", session_id=session)
    assert off.status_code == 200, off.text
    assert off.json()["data"]["policy"]["strategy"] == "standard"
    after = (await client.get(f"/api/v1/runs/{task.run_id}")).json()
    assert (before["generation"], before["config_digest"]) == (
        after["generation"],
        after["config_digest"],
    )
    assert (await client.get(f"/api/v1/sessions/{session}")).json()[
        "permission_level"
    ] == permissions
    assert (await repository.get(task.id)).execution_epoch == 0
    async with repository.database.engine.connect() as connection:
        assert await review_usage(connection, task.development_id) == 0


async def test_goal_dispatch_completion_gap_replays_original_mutation(
    app, client, assigned, monkeypatch
):
    _, task = assigned
    session = await session_for(app, task)
    database = app.state.commands.database
    original = database.mutate

    async def fail_completion(method, path, *args, **kwargs):
        if path == "/api/v1/commands/execute":
            raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "Completion storage failed.", 503)
        return await original(method, path, *args, **kwargs)

    monkeypatch.setattr(database, "mutate", fail_completion)
    failed = await control(client, task, session_id=session)
    assert failed.status_code == 503
    monkeypatch.setattr(database, "mutate", original)
    resumed = await control(client, task, session_id=session)
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["data"]["policy"]["revision"] == 2


async def test_goal_control_rejects_changed_generation_without_starting_any_task(
    app, client, assigned
):
    repository, task = assigned
    session = await session_for(app, task)
    response = await control(
        client, task, session_id=session, expected_generation=task.generation + 1
    )
    assert response.status_code == 409, response.text
    status = await control(client, task, "status", key="status", session_id=session)
    assert status.status_code == 200, status.text
    assert status.json()["data"]["policy"]["strategy"] == "standard"
    assert status.json()["data"]["admissions_used"] == 0
    assert status.json()["data"]["progress"]["total"] == 0
    assert status.json()["data"]["progress"]["verification"] == "pending"
    assert len(await repository.list()) == 1


async def test_goal_control_and_delivery_admission_are_serialized_at_the_policy_revision(
    app, client, assigned
):
    _, task = assigned
    session = await session_for(app, task)
    journal = ExecutionJournal(app.state.connections.business)
    enabled = await control(client, task, session_id=session)
    assert enabled.status_code == 200, enabled.text
    with pytest.raises(ServiceError) as error:
        await journal.phase(
            task.run_id,
            task.generation,
            PhaseSummary(phase="response", status="started"),
            policy_revision=1,
        )
    assert error.value.details["reason"] == "verification_policy_changed"
    await journal.phase(
        task.run_id,
        task.generation,
        PhaseSummary(phase="response", status="started"),
        policy_revision=2,
    )
    late = await control(client, task, "off", 2, "late-off", session_id=session)
    assert late.status_code == 409
    assert late.json()["error"]["details"]["reason"] == "goal_delivery_started"


async def test_first_message_admits_goal_atomically_and_replays_one_task(start_service):
    from tests.api.test_session_starts import body
    from zeekagent.adapters.storage.api.development_repository import get_development

    app, client, controls, *_ = start_service
    controls["main_release"].clear()
    request = body(verification_strategy="goal")
    headers = {"Idempotency-Key": "first-goal"}
    response = await client.post("/api/v1/sessions", json=request, headers=headers)
    assert response.status_code == 201, response.text
    replay = await client.post("/api/v1/sessions", json=request, headers=headers)
    assert replay.json() == response.json()
    run = await app.state.runs.get(response.json()["run"]["run_id"])
    async with app.state.connections.business.engine.connect() as connection:
        development = await get_development(connection, run.development_id)
    assert development.verification_policy.strategy == "goal"
    assert development.verification_policy.revision == 1
