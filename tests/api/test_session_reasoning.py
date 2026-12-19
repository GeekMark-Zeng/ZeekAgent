"""Session effort overrides are local, versioned, and frozen when a turn is accepted."""

import json

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_forks import finish_fork, fork, preview, record
from tests.api.test_session_starts import body
from tests.api.test_session_starts import start_service as start_service
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.contexts import ContextService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import SessionCreate, SessionPatch


async def test_first_message_and_session_patch_round_trip_effort_with_version_checks(start_service):
    _, client, controls, path, document = start_service
    controls["main_release"].clear()
    controls["release"].clear()
    document["providers"]["test"]["definition"]["model_profiles"][0].update(
        reasoning=True, reasoning_effort="low", reasoning_effort_levels=["low", "high"]
    )
    path.write_text(json.dumps(document), encoding="utf-8")
    response = await client.post(
        "/api/v1/sessions",
        json=body(reasoning_effort="high"),
        headers={"Idempotency-Key": "effort"},
    )
    assert response.status_code == 201, response.text
    started = response.json()
    assert started["session"]["reasoning_effort"] == "high"
    assert_design_schema("SessionStarted", started)
    await controls["main_entered"].wait()
    location = f"/api/v1/sessions/{started['session']['id']}"
    before = await client.get(location)
    assert before.json()["reasoning_effort"] == "high"
    reset = await client.patch(
        location, json={"reasoning_effort": None}, headers={"If-Match": before.headers["etag"]}
    )
    assert reset.status_code == 200, reset.text
    assert reset.json()["reasoning_effort"] is None
    assert_design_schema("Session", reset.json())
    stale = await client.patch(
        location, json={"reasoning_effort": "low"}, headers={"If-Match": before.headers["etag"]}
    )
    assert stale.status_code == 412
    invalid = await client.patch(
        location, json={"reasoning_effort": "High"}, headers={"If-Match": reset.headers["etag"]}
    )
    assert invalid.status_code == 422


async def test_session_effort_reaches_model_and_context_without_changing_accepted_runs(execution):
    runs, driver, identifier, requests, path, document = execution
    document["providers"]["test"]["definition"]["model_profiles"][0].update(
        reasoning=True, reasoning_effort="low", reasoning_effort_levels=["low", "high"]
    )
    path.write_text(json.dumps(document), encoding="utf-8")
    resources = ResourceService(runs.database)
    session = await resources.get_session(identifier)
    await resources.update_session(
        identifier, SessionPatch(reasoning_effort="high"), session.version
    )
    first = await accept(runs, identifier, "first")
    session = await resources.get_session(identifier)
    await resources.update_session(identifier, SessionPatch(reasoning_effort=None), session.version)
    await driver.execute(await runs.claim("first"))
    assert (await runs.get(first.id)).status == "succeeded"
    assert requests[0]["reasoning_effort"] == "high"
    assert (
        await ContextService(runs.database).get(session_id=identifier)
    ).reasoning_effort == "high"
    assert (await runs.configuration(first.id)).model_binding.profile.reasoning_effort == "high"
    second = await accept(runs, identifier, "second")
    assert (await runs.configuration(second.id)).model_binding.profile.reasoning_effort == "low"
    sibling = await resources.create_session(
        SessionCreate(
            workspace_id=None,
            execution_mode="trusted_local",
        ),
        "sibling",
    )
    other = await accept(runs, sibling.body["id"], "other")
    assert (await runs.configuration(other.id)).model_binding.profile.reasoning_effort == "low"
    assert json.loads(path.read_text(encoding="utf-8")) == document


@pytest.mark.parametrize("reasoning, levels", [(False, []), (True, ["low"])])
async def test_incompatible_effort_is_rejected_before_accepting_a_turn(
    execution, reasoning, levels
):
    runs, _, identifier, _, path, document = execution
    document["providers"]["test"]["definition"]["model_profiles"][0].update(
        reasoning=reasoning, reasoning_effort_levels=levels
    )
    path.write_text(json.dumps(document), encoding="utf-8")
    resources = ResourceService(runs.database)
    session = await resources.get_session(identifier)
    await resources.update_session(
        identifier, SessionPatch(reasoning_effort="high"), session.version
    )
    with pytest.raises(ServiceError) as error:
        await accept(runs, identifier, "invalid")
    assert error.value.code == ErrorCode.INVALID_REQUEST
    assert error.value.details["field"] == "reasoning_effort"
    assert (await resources.get_session(identifier)).active_run_id is None


async def test_unknown_effort_levels_allow_explicit_custom_values(execution):
    runs, _, identifier, _, path, document = execution
    document["providers"]["test"]["definition"]["model_profiles"][0].update(reasoning=True)
    path.write_text(json.dumps(document), encoding="utf-8")
    resources = ResourceService(runs.database)
    session = await resources.get_session(identifier)
    await resources.update_session(
        identifier, SessionPatch(reasoning_effort="custom-level"), session.version
    )
    run = await accept(runs, identifier)
    assert (
        await runs.configuration(run.id)
    ).model_binding.profile.reasoning_effort == "custom-level"


async def test_fork_preserves_the_conversation_effort_preference(app, client):
    source = (
        await seed_session(
            client,
            json={
                "workspace_id": None,
                "execution_mode": "trusted_local",
                "reasoning_effort": "high",
            },
            headers={"Idempotency-Key": "source-effort"},
        )
    ).json()
    message = await record(app, source["id"])
    prepared = await preview(client, source["id"], message)
    await fork(client, source["id"], prepared)
    child = (await finish_fork(app)).result.session_id
    restored = await client.get(f"/api/v1/sessions/{child}")
    assert restored.status_code == 200
    assert restored.json()["reasoning_effort"] == "high"
