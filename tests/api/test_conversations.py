"""Persistent resources and history read APIs, without a UI or a remote model."""

import asyncio
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from tests.api.contracts import assert_design_schema
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.connections import Connections
from zeekagent.config import AppSettings
from zeekagent.domain.resources import ContentBlock, InputTextBlock, SessionCreate, UserInput
from zeekagent.service.bootstrap import create_app


def create_session(client: TestClient, key: str = "create-session", **overrides):
    return seed_session(
        client,
        headers={"Idempotency-Key": key},
        json={"workspace_id": None, "execution_mode": "trusted_local", **overrides},
    )


def test_workspace_registration_canonicalizes_paths_and_replays_without_filesystem_access(
    client: TestClient, tmp_path: Path
):
    root = tmp_path / "workspace"
    root.mkdir()
    body = {"root_path": str(root / "."), "name": "Workspace"}
    first = client.post("/api/v1/workspaces", json=body, headers={"Idempotency-Key": "create-root"})
    assert first.status_code == 201
    assert first.json()["root_path"] == str(root.resolve())
    assert first.headers["etag"] == '"1"'
    assert_design_schema("Workspace", first.json())
    root.rmdir()
    replay = client.post(
        "/api/v1/workspaces", json=body, headers={"Idempotency-Key": "create-root"}
    )
    assert replay.status_code == 201
    assert replay.json() == first.json()
    assert client.get(first.headers["location"]).json() == first.json()


def test_preexisting_workspace_free_session_persists_across_restart(settings):
    with TestClient(
        create_app(settings), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000)
    ) as client:
        created = create_session(client)
        assert created.status_code == 201
        assert created.json()["workspace_id"] is None
        assert created.json()["working_copy_id"] is None
        assert_design_schema("Session", created.json())
    with TestClient(
        create_app(settings), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000)
    ) as client:
        assert client.get(created.headers["location"]).json() == created.json()


def test_workspace_rename_is_versioned_and_keeps_the_registered_root(client, tmp_path):
    root = tmp_path / "registered-root"
    root.mkdir()
    created = client.post(
        "/api/v1/workspaces",
        json={"root_path": str(root)},
        headers={"Idempotency-Key": "workspace"},
    )
    path = created.headers["location"]
    changed = client.patch(path, json={"name": "Renamed"}, headers={"If-Match": '"1"'})
    assert changed.status_code == 200
    assert changed.json()["name"] == "Renamed"
    assert changed.json()["root_path"] == created.json()["root_path"]
    assert changed.headers["etag"] == '"2"'
    assert (
        client.patch(path, json={"name": "Stale"}, headers={"If-Match": '"1"'}).status_code == 412
    )
    page = client.get("/api/v1/workspaces").json()
    assert page["items"] == [changed.json()]
    assert_design_schema("WorkspacePage", page)


def test_optional_workspace_name_cannot_be_explicit_null(client: TestClient, tmp_path: Path):
    response = client.post(
        "/api/v1/workspaces",
        json={"root_path": str(tmp_path), "name": None},
        headers={"Idempotency-Key": "null-name"},
    )
    assert response.status_code == 422
    schema = client.get("/openapi.json").json()["components"]["schemas"]["WorkspaceCreate"]
    assert schema["properties"]["name"]["type"] == "string"
    assert "anyOf" not in schema["properties"]["name"]


def test_session_modifications_require_a_fresh_version(client: TestClient):
    created = create_session(client)
    path = created.headers["location"]
    assert client.patch(path, json={"title": "First"}).status_code == 428
    changed = client.patch(path, json={"title": "First"}, headers={"If-Match": '"1"'})
    assert changed.status_code == 200
    assert changed.headers["etag"] == '"2"'
    stale = client.patch(path, json={"title": "Lost update"}, headers={"If-Match": '"1"'})
    assert stale.status_code == 412
    assert client.get(path).json()["title"] == "First"


@pytest.mark.parametrize(
    "body", [{}, {"title": None}, {"archived": "true"}, {"permission": "full"}]
)
def test_session_patch_rejects_empty_invalid_or_unknown_fields(client: TestClient, body):
    path = create_session(client).headers["location"]
    response = client.patch(path, json=body, headers={"If-Match": '"1"'})
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "invalid_request"
    assert client.get(path).json()["version"] == 1


def test_model_ref_can_be_explicitly_cleared_without_clearing_other_fields(client: TestClient):
    path = create_session(client, model_ref="provider/model", title="Retained").headers["location"]
    response = client.patch(path, json={"model_ref": None}, headers={"If-Match": '"1"'})
    assert response.status_code == 200
    assert response.json()["model_ref"] is None
    assert response.json()["title"] == "Retained"


def test_session_list_pages_are_frozen_while_resources_are_updated(client: TestClient):
    first = create_session(client, "one", title="First").json()
    second = create_session(client, "two", title="Second").json()
    page = client.get("/api/v1/sessions", params={"limit": 1}).json()
    assert page["items"][0]["id"] == first["id"]
    client.patch(
        f"/api/v1/sessions/{second['id']}", json={"title": "Updated"}, headers={"If-Match": '"1"'}
    )
    create_session(client, "three", title="Third")
    next_page = client.get("/api/v1/sessions", params={"cursor": page["next_cursor"]}).json()
    assert [item["title"] for item in next_page["items"]] == ["Second"]
    assert next_page["next_cursor"] is None
    assert_design_schema("SessionPage", next_page)


def test_archiving_filters_the_list_without_deleting_the_session(client: TestClient):
    created = create_session(client)
    archived = client.patch(
        created.headers["location"], json={"archived": True}, headers={"If-Match": '"1"'}
    )
    assert archived.status_code == 200
    assert client.get("/api/v1/sessions", params={"archived": "false"}).json()["items"] == []
    assert client.get(created.headers["location"]).json()["archived"] is True


def test_missing_workspace_and_missing_idempotency_key_are_rejected(client: TestClient):
    assert create_session(client, workspace_id="missing").status_code == 404
    response = client.post(
        "/api/v1/sessions", json={"workspace_id": None, "execution_mode": "trusted_local"}
    )
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "invalid_request"


@pytest.fixture
def populated(settings: AppSettings):
    async def seed():
        connections = Connections(settings)
        await connections.open()
        try:
            assert connections.business is not None
            resource_service = ResourceService(connections.business)
            session = await resource_service.create_session(
                SessionCreate(workspace_id=None, execution_mode="trusted_local"), "seed"
            )
            session_id = str(session.body["id"])
            history = HistoryService(connections.business)
            async with connections.business.transaction() as transaction:
                turn = await history.record_turn(
                    transaction,
                    session_id,
                    UserInput(
                        content_blocks=[
                            InputTextBlock(
                                type="text", text="Use PostgreSQL\u6570\u636e\u5e93 for durability."
                            )
                        ]
                    ),
                )
                await history.record_message(
                    transaction,
                    session_id,
                    "assistant",
                    [ContentBlock(type="text", text="Decision stored.")],
                    turn_id=turn.id,
                    agent_name="zeekagent",
                )
            return session_id, turn.id
        finally:
            await connections.close()

    session_id, turn_id = asyncio.run(seed())
    with TestClient(
        create_app(settings), base_url="http://127.0.0.1:8765", client=("127.0.0.1", 50000)
    ) as client:
        yield client, session_id, turn_id


def test_history_readback_keeps_original_messages_and_turn_references(populated):
    client, session_id, turn_id = populated
    page = client.get(f"/api/v1/sessions/{session_id}/messages").json()
    assert [message["role"] for message in page["items"]] == ["user", "assistant"]
    assert all(message["turn_id"] == turn_id for message in page["items"])
    assert_design_schema("MessagePage", page)
    message = page["items"][0]
    assert client.get(f"/api/v1/messages/{message['id']}").json() == message
    turns = client.get(f"/api/v1/sessions/{session_id}/turns").json()
    assert turns["items"][0]["id"] == turn_id
    assert_design_schema("TurnPage", turns)
    assert client.get(f"/api/v1/turns/{turn_id}").json() == turns["items"][0]


@pytest.mark.parametrize(
    "query", ["POSTGRESQL", "\u6570\u636e\u5e93", "PostgreSQL\u6570\u636e\u5e93"]
)
def test_keyword_search_supports_english_and_adjacent_chinese(populated, query):
    client, session_id, _ = populated
    response = client.get(
        "/api/v1/messages/search", params={"query": query, "session_id": session_id}
    )
    assert response.status_code == 200
    page = response.json()
    assert len(page["items"]) == 1
    assert page["items"][0]["message"]["role"] == "user"
    assert "PostgreSQL" in page["items"][0]["snippet"]
    assert_design_schema("MessageHitPage", page)


def test_search_respects_role_filters_and_treats_operators_as_literal_keywords(populated):
    client, session_id, _ = populated
    filtered = client.get(
        "/api/v1/messages/search",
        params={"query": "PostgreSQL", "session_id": session_id, "role": "assistant"},
    )
    assert filtered.json()["items"] == []
    literal = client.get("/api/v1/messages/search", params={"query": "PostgreSQL OR missing"})
    assert literal.status_code == 200
    assert literal.json()["items"] == []


def test_runtime_openapi_documents_required_headers_and_patch_nullability(client: TestClient):
    spec = client.get("/openapi.json").json()
    post = spec["paths"]["/api/v1/sessions"]["post"]
    assert any(
        item["name"] == "Idempotency-Key" and item["required"] for item in post["parameters"]
    )
    patch = spec["paths"]["/api/v1/sessions/{session_id}"]["patch"]
    assert any(item["name"] == "If-Match" and item["required"] for item in patch["parameters"])
    schema = spec["components"]["schemas"]["SessionPatch"]
    assert schema["minProperties"] == 1
    assert schema["properties"]["title"]["type"] == "string"
    assert {"type": "null"} in schema["properties"]["model_ref"]["anyOf"]
