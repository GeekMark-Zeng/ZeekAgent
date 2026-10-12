"""Commands reuse typed actions, stable dispatch identities, and scoped completion snapshots."""

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service
from zeekagent.domain.errors import ErrorCode, ServiceError


async def command(client, name, key, session=None, version=None, args=None):
    body = {"name": name, "args": args or {}}
    if session is not None:
        body["session_id"] = session
    if version is not None:
        body["expected_version"] = version
    return await client.post(
        "/api/v1/commands/execute", json=body, headers={"Idempotency-Key": key}
    )


async def test_all_builtins_are_discoverable_and_paginated_without_model_calls(running_service):
    _, client, probe, session = running_service
    first = await client.get("/api/v1/commands", params={"limit": 5, "session_id": session})
    assert first.status_code == 200, first.text
    assert_design_schema("CommandPage", first.json())
    names = [item["name"] for item in first.json()["items"]]
    cursor = first.json()["next_cursor"]
    while cursor:
        response = await client.get(
            "/api/v1/commands", params={"limit": 5, "session_id": session, "cursor": cursor}
        )
        assert response.status_code == 200, response.text
        names.extend(item["name"] for item in response.json()["items"])
        cursor = response.json()["next_cursor"]
    assert set(names) == {
        "plan",
        "build",
        "model",
        "tree",
        "fork",
        "export",
        "clear",
        "help",
        "agents",
        "skills",
        "mcp",
        "permissions",
    }
    assert len(names) == 12
    assert not probe.requests


@pytest.mark.parametrize("name", ["help", "agents", "skills", "mcp", "permissions", "tree"])
async def test_read_commands_return_contract_data_without_starting_a_run(running_service, name):
    _, client, probe, session = running_service
    response = await command(client, name, name, session)
    assert response.status_code == 200, response.text
    assert_design_schema("CommandResult", response.json())
    assert response.json()["kind"] == "data"
    assert (await command(client, name, name, session)).json() == response.json()
    assert not probe.requests


async def test_permissions_command_reports_the_current_session_authority(running_service):
    _, client, _, session_id = running_service
    path = f"/api/v1/sessions/{session_id}"
    session = await client.get(path)
    changed = await client.patch(
        path, json={"permission_level": "full"}, headers={"If-Match": session.headers["etag"]}
    )
    assert changed.status_code == 200, changed.text
    response = await command(client, "permissions", "session-authority", session_id)
    assert response.status_code == 200, response.text
    assert response.json()["data"]["session_permission_level"] == "full"
    assert response.json()["data"]["authority"] == "session"


@pytest.mark.parametrize(
    "name,args", [("plan", {}), ("build", {}), ("model", {"model_ref": "test/test-model"})]
)
async def test_session_commands_use_cas_and_do_not_start_execution(running_service, name, args):
    _, client, probe, session = running_service
    response = await command(client, name, "switch", session, 1, args)
    assert response.status_code == 200, response.text
    changed = response.json()["data"]["session"]
    assert changed["version"] == 2
    assert changed["model_ref" if name == "model" else "mode"] == (
        "test/test-model" if name == "model" else "deepbuild" if name == "build" else name
    )
    assert (await command(client, name, "switch", session, 1, args)).json() == response.json()
    assert (await command(client, name, "stale", session, 1, args)).status_code == 412
    assert not probe.requests


async def test_dispatch_gap_reuses_the_completed_session_mutation(running_service, monkeypatch):
    app, client, _, session = running_service
    database = app.state.commands.database
    original = database.mutate

    async def fail_completion(method, path, *args, **kwargs):
        if path == "/api/v1/commands/execute":
            raise ServiceError(ErrorCode.DEPENDENCY_UNAVAILABLE, "Completion storage failed.", 503)
        return await original(method, path, *args, **kwargs)

    monkeypatch.setattr(database, "mutate", fail_completion)
    failed = await command(client, "plan", "gap", session, 1)
    assert failed.status_code == 503
    assert (await client.get(f"/api/v1/sessions/{session}")).json()["version"] == 2
    conflict = await command(client, "build", "gap", session, 2)
    assert conflict.status_code == 409
    monkeypatch.setattr(database, "mutate", original)
    resumed = await command(client, "plan", "gap", session, 1)
    assert resumed.status_code == 200, resumed.text
    assert resumed.json()["data"]["session"]["version"] == 2


async def test_fork_export_and_clear_reuse_their_typed_services(running_service):
    _, client, _, session = running_service
    created = await create_turn(client, session, "history")
    await wait_status(client, created.json()["run_id"], {"succeeded"})
    fork = await command(client, "fork", "fork", session)
    assert fork.status_code == 200, fork.text
    assert fork.json()["kind"] == "preview"
    assert_design_schema("ForkPreview", fork.json()["data"])
    exported = await command(client, "export", "export", session)
    assert exported.status_code == 200, exported.text
    assert exported.json()["kind"] == "job"
    assert_design_schema("JobAccepted", exported.json()["data"])
    observed = (await client.get(f"/api/v1/sessions/{session}/context")).json()
    cleared = await command(client, "clear", "clear", session, observed["version"])
    assert cleared.status_code == 200, cleared.text
    assert_design_schema("ContextClearResult", cleared.json()["data"])
    assert (
        await command(client, "clear", "clear", session, observed["version"])
    ).json() == cleared.json()


@pytest.mark.parametrize("kind", ["agents", "skills", "models", "mcp", "commands"])
async def test_catalog_filters_are_scoped_and_do_not_invoke_dependencies(running_service, kind):
    _, client, probe, session = running_service
    response = await client.get(f"/api/v1/catalogs/{kind}", params={"session_id": session})
    assert response.status_code == 200, response.text
    assert_design_schema("CatalogPage", response.json())
    empty = await client.get(
        f"/api/v1/catalogs/{kind}", params={"session_id": session, "query": "NO_MATCH_STRING"}
    )
    assert empty.json()["items"] == []
    assert not probe.requests


@pytest.mark.parametrize(
    "body",
    [
        {"name": "plan", "args": {}},
        {"name": "model", "args": {}},
        {"name": "help", "args": {"run_shell": "ignored"}},
        {"name": "export", "args": {"format": "unsupported"}},
        {"name": "help", "args": {"command": None}},
        {"name": "undeclared", "args": {}},
    ],
)
async def test_invalid_command_input_cannot_reach_an_action(running_service, body):
    _, client, probe, _ = running_service
    response = await client.post(
        "/api/v1/commands/execute", json=body, headers={"Idempotency-Key": "invalid"}
    )
    assert response.status_code == 422, response.text
    assert not probe.requests


async def test_model_completion_qualified_name_is_a_resolvable_reference(running_service):
    from zeekagent.configuration.model_selection import ModelResolver

    app, client, _, session = running_service
    response = await client.get("/api/v1/catalogs/models", params={"session_id": session})
    item = response.json()["items"][0]
    resolver = ModelResolver(app.state.connections.business, app.state.settings)
    selected = await resolver.resolve(
        workspace_id=None,
        turn_model=item["qualified_name"],
        turn_model_present=True,
        session_model=None,
    )
    assert selected.profile.name == "test-model"
