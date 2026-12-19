"""Workflow version APIs publish real compilations and retain immutable history."""

import asyncio
from copy import deepcopy
from pathlib import Path

import pytest
import yaml
from sqlalchemy import func, select

from tests.api.contracts import assert_design_schema
from tests.api.test_workflow_conversion import app as app
from tests.api.test_workflow_conversion import client as client
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workflows import create
from tests.persistence.test_workflow_versions import approval_document as approval_document
from zeekagent.adapters.storage.internal.persistence.workflow_tables import workflow_versions
from zeekagent.domain.workflow_resources import WorkflowVersionCreate


async def publish(client, resource, document, key="version", **fields):
    return await client.post(
        f"/api/v1/workflows/{resource['id']}/versions",
        headers={"If-Match": f'"{resource["version"]}"', "Idempotency-Key": key},
        json={"source": {"format": "json", "document": document}, **fields},
    )


async def test_publish_version_updates_current_pointer_and_preserves_typed_readback(
    client, approval_document
):
    created = (await create(client, approval_document)).json()
    published = await publish(client, created, approval_document)
    assert published.status_code == 201, published.text
    version = published.json()
    assert_design_schema("WorkflowVersion", version)
    assert version["compiled_graph_digest"].startswith("sha256:")
    assert version["resource_digests"] == {}
    readback = await client.get(published.headers["Location"])
    assert readback.json() == version
    assert readback.headers["ETag"] == published.headers["ETag"]
    resource = (await client.get(f"/api/v1/workflows/{created['id']}")).json()
    assert resource["current_version_id"] == version["id"]
    assert resource["version"] == created["version"] + 1
    assert resource["enabled"] is False
    page = (await client.get(f"/api/v1/workflows/{created['id']}/versions")).json()
    assert_design_schema("WorkflowVersionPage", page)
    assert page["items"] == [version]


async def test_create_enabled_workflow_compiles_and_publishes_initial_version(
    client, approval_document
):
    response = await create(client, approval_document, enabled=True)
    assert response.status_code == 201, response.text
    resource = response.json()
    assert resource["enabled"] is True
    assert resource["current_version_id"]
    version = await client.get(
        f"/api/v1/workflows/{resource['id']}/versions/{resource['current_version_id']}"
    )
    assert version.status_code == 200
    assert version.json()["compiler_version"] == "zeek.workflow.compiler/2"


async def test_validation_compiles_without_publishing_versions(app, client, approval_document):
    response = await client.post(
        "/api/v1/workflow-validations",
        json={"source": {"format": "yaml", "yaml": yaml.safe_dump(approval_document)}},
    )
    assert response.status_code == 200, response.text
    assert_design_schema("ValidationResult", response.json())
    assert response.json()["valid"] is True
    assert response.json()["compiled_graph_digest"].startswith("sha256:")
    async with app.state.connections.business.engine.connect() as connection:
        assert await connection.scalar(select(func.count()).select_from(workflow_versions)) == 0
    assert (await client.get("/api/v1/workflows")).json()["items"] == []


async def test_version_request_replays_after_parent_version_has_advanced(client, approval_document):
    resource = (await create(client, approval_document)).json()
    first = await publish(client, resource, approval_document)
    assert first.status_code == 201
    assert (await publish(client, resource, approval_document)).json() == first.json()
    changed = dict(resource, version=resource["version"] + 1)
    conflict = await publish(client, changed, approval_document)
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "idempotency_conflict"


async def test_new_version_does_not_mutate_prior_compilation(client, approval_document):
    resource = (await create(client, approval_document)).json()
    first = (await publish(client, resource, approval_document)).json()
    current = (await client.get(f"/api/v1/workflows/{resource['id']}")).json()
    approval_document["nodes"]["approve"]["prompt"] = "New approval wording"
    second_response = await publish(client, current, approval_document, key="second")
    assert second_response.status_code == 201, second_response.text
    second = second_response.json()
    assert second["version"] == first["version"] + 1
    assert second["id"] != first["id"]
    assert second["compiled_graph_digest"] != first["compiled_graph_digest"]
    old = await client.get(f"/api/v1/workflows/{resource['id']}/versions/{first['id']}")
    assert old.json() == first


async def test_unknown_agent_prevents_version_publication_without_changing_source(client, document):
    resource = (await create(client, document)).json()
    path = Path(resource["source"]["path"])
    before = await asyncio.to_thread(path.read_bytes)
    document["nodes"]["draft"]["agent_ref"] = "missing-agent"
    response = await publish(client, resource, document)
    assert response.status_code == 404
    assert await asyncio.to_thread(path.read_bytes) == before
    current = (await client.get(f"/api/v1/workflows/{resource['id']}")).json()
    assert current["current_version_id"] is None


async def test_version_source_cannot_rename_workflow_identity(client, approval_document):
    resource = (await create(client, approval_document)).json()
    approval_document["id"] = "other"
    response = await publish(client, resource, approval_document)
    assert response.status_code == 422


async def test_version_write_recovers_prepared_compilation_and_exact_response(
    app, client, approval_document, monkeypatch
):
    resource = (await create(client, approval_document)).json()
    service = app.state.workflow_versions
    request = WorkflowVersionCreate.model_validate(
        {"source": {"format": "json", "document": approval_document}}
    )
    original = app.state.workflows.mutations.apply

    async def interrupted(*args):
        raise RuntimeError("Simulated source write interruption")

    monkeypatch.setattr(app.state.workflows.mutations, "apply", interrupted)
    with pytest.raises(RuntimeError):
        await service.create(resource["id"], request, resource["version"], "recover-version")
    monkeypatch.setattr(app.state.workflows.mutations, "apply", original)
    await app.state.workflows.recover()
    recovered = await service.create(
        resource["id"], request, resource["version"], "recover-version"
    )
    assert recovered.status_code == 201
    assert (
        await service.get(resource["id"], recovered.body["id"])
    ).compiled_graph_digest == recovered.body["compiled_graph_digest"]


async def test_retained_version_protects_subgraph_after_current_source_removes_reference(
    client, approval_document
):
    child = (await create(client, approval_document, enabled=True)).json()
    child_version = (
        await client.get(f"/api/v1/workflows/{child['id']}/versions/{child['current_version_id']}")
    ).json()
    parent = deepcopy(approval_document)
    parent["id"] = "parent"
    parent["nodes"]["approve"] = {
        "type": "subgraph",
        "workflow_ref": child["id"],
        "workflow_digest": child_version["compiled_graph_digest"],
        "input_schema": {"$ref": "#/$defs/Topic"},
        "output_schema": {"$ref": "#/$defs/Draft"},
        "bindings": {"topic": {"from": "/input/topic"}},
    }
    created = await create(client, parent, key="parent", enabled=True)
    assert created.status_code == 201, created.text
    parent_resource = created.json()
    replacement = deepcopy(approval_document)
    replacement["id"] = "parent"
    assert (
        await publish(client, parent_resource, replacement, key="replace-parent")
    ).status_code == 201
    blocked = await client.delete(
        f"/api/v1/workflows/{child['id']}", headers={"If-Match": f'"{child["version"]}"'}
    )
    assert blocked.status_code == 409
    assert (
        parent_resource["current_version_id"]
        in blocked.json()["error"]["details"]["workflow_version_ids"]
    )


async def test_invalid_display_metadata_is_rejected_before_version_source_write(
    client, approval_document
):
    resource = (await create(client, approval_document)).json()
    path = Path(resource["source"]["path"])
    original = await asyncio.to_thread(path.read_bytes)
    approval_document["display"] = {"name": ["invalid"]}
    response = await publish(client, resource, approval_document)
    assert response.status_code == 422
    assert await asyncio.to_thread(path.read_bytes) == original


async def test_same_compilation_reuses_version_identity_without_duplicate_rows(
    client, approval_document
):
    resource = (await create(client, approval_document)).json()
    first = await publish(client, resource, approval_document)
    current = (await client.get(f"/api/v1/workflows/{resource['id']}")).json()
    second = await publish(client, current, approval_document, key="same-compilation")
    assert second.status_code == 201, second.text
    assert second.json() == first.json()
    page = (await client.get(f"/api/v1/workflows/{resource['id']}/versions")).json()
    assert len(page["items"]) == 1


async def test_compiled_workflow_protects_its_custom_agent_source(client, approval_document):
    created_agent = await client.post(
        "/api/v1/agents",
        headers={"Idempotency-Key": "workflow-agent"},
        json={
            "definition": {
                "name": "workflow-agent",
                "type": "main",
                "description": "Workflow agent",
                "system_prompt": "Return the requested result.",
                "tools": [],
            },
            "write_scope": {"scope": "user"},
        },
    )
    assert created_agent.status_code == 201
    agent = created_agent.json()
    approval_document["nodes"]["approve"] = {
        "type": "agent",
        "agent_ref": agent["id"],
        "model_ref": None,
        "tools": [],
        "input_schema": {"$ref": "#/$defs/Topic"},
        "output_schema": {"$ref": "#/$defs/Draft"},
        "bindings": {"topic": {"from": "/input/topic"}},
    }
    workflow = await create(client, approval_document, enabled=True)
    assert workflow.status_code == 201, workflow.text
    deleted = await client.delete(
        f"/api/v1/agents/{agent['id']}", headers={"If-Match": created_agent.headers["ETag"]}
    )
    assert deleted.status_code == 409
    assert (
        workflow.json()["current_version_id"]
        in deleted.json()["error"]["details"]["workflow_version_ids"]
    )
