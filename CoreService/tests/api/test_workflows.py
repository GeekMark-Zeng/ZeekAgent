"""Workflow APIs publish durable source resources and preserve versioned mutation semantics."""

import asyncio
from pathlib import Path

import pytest
import yaml

from tests.api.contracts import assert_design_schema
from tests.api.test_workflow_conversion import app as app
from tests.api.test_workflow_conversion import client as client
from tests.api.test_workflow_conversion import document as document
from zeekagent.domain.workflow_resources import WorkflowCreate


async def create(client, document, key="workflow", **fields):
    return await client.post(
        "/api/v1/workflows",
        headers={"Idempotency-Key": key},
        json={
            "name": "Workflow title",
            "description": "Workflow description",
            "write_scope": {"scope": "user"},
            "document": document,
            **fields,
        },
    )


async def test_create_list_and_read_preserve_source_and_do_not_forge_compilation(client, document):
    created = await create(client, document)
    assert created.status_code == 201, created.text
    resource = created.json()
    assert_design_schema("Workflow", resource)
    assert resource["current_version_id"] is None
    assert resource["enabled"] is False
    assert set(resource["node_types"]) == {"agent", "branch", "approval", "mcp_tool", "subgraph"}
    path = Path(resource["source"]["path"])
    assert (
        yaml.safe_load(await asyncio.to_thread(path.read_text, encoding="utf-8"))["schema_version"]
        == "zeek.workflow/1"
    )
    reread = await client.get(created.headers["Location"])
    assert reread.json() == resource
    assert reread.headers["ETag"] == created.headers["ETag"]
    page = (await client.get("/api/v1/workflows")).json()
    assert_design_schema("WorkflowPage", page)
    assert page["items"] == [resource]


async def test_create_replays_exact_response_and_rejects_changed_semantics(client, document):
    first = await create(client, document)
    assert (await create(client, document)).json() == first.json()
    changed = await create(client, document, name="different")
    assert changed.status_code == 409
    assert changed.json()["error"]["code"] == "idempotency_conflict"


async def test_title_patch_updates_display_metadata_and_requires_current_etag(client, document):
    created = await create(client, document)
    path = created.headers["Location"]
    changed = await client.patch(
        path, headers={"If-Match": created.headers["ETag"]}, json={"name": "New title"}
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["name"] == "New title"
    assert changed.json()["version"] == created.json()["version"] + 1
    source = yaml.safe_load(
        await asyncio.to_thread(Path(changed.json()["source"]["path"]).read_text, encoding="utf-8")
    )
    assert source["display"]["name"] == "New title"
    stale = await client.patch(
        path, headers={"If-Match": created.headers["ETag"]}, json={"description": "stale"}
    )
    assert stale.status_code == 412
    assert (await client.patch(path, json={"name": "Missing version"})).status_code == 428


async def test_uncompiled_source_cannot_be_enabled(client, document):
    created = await create(client, document)
    response = await client.patch(
        created.headers["Location"],
        headers={"If-Match": created.headers["ETag"]},
        json={"enabled": True},
    )
    assert response.status_code == 503
    assert (await client.get(created.headers["Location"])).json()["enabled"] is False


async def test_delete_removes_source_and_catalog_entry(client, document):
    created = await create(client, document)
    source = Path(created.json()["source"]["path"])
    response = await client.delete(
        created.headers["Location"], headers={"If-Match": created.headers["ETag"]}
    )
    assert response.status_code == 204
    assert not await asyncio.to_thread(source.exists)
    assert (await client.get(created.headers["Location"])).status_code == 404


async def test_duplicate_document_identity_requires_a_new_version_not_another_resource(
    client, document
):
    assert (await create(client, document)).status_code == 201
    duplicate = await create(client, document, key="another")
    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "dependency_conflict"


async def test_invalid_binding_is_rejected_before_a_source_file_is_written(app, client, document):
    document["nodes"]["score"]["bindings"]["text"] = {"value": 5}
    response = await create(client, document)
    assert response.status_code == 422
    assert list((app.state.workflows.catalog.settings.data_dir / "workflows").glob("*.yaml")) == []


async def test_external_source_edit_invalidates_stale_metadata_patch(client, document):
    created = await create(client, document)
    path = Path(created.json()["source"]["path"])
    value = yaml.safe_load(await asyncio.to_thread(path.read_text, encoding="utf-8"))
    value["nodes"]["draft"]["prompt"] = "Changed outside the service."
    await asyncio.to_thread(path.write_text, yaml.safe_dump(value), encoding="utf-8")
    response = await client.patch(
        created.headers["Location"],
        headers={"If-Match": created.headers["ETag"]},
        json={"name": "Stale title"},
    )
    assert response.status_code == 412
    assert (
        yaml.safe_load(await asyncio.to_thread(path.read_text, encoding="utf-8"))["nodes"]["draft"][
            "prompt"
        ]
        == value["nodes"]["draft"]["prompt"]
    )


async def test_prepared_source_creation_recovers_and_replays_original_request(
    app, document, monkeypatch
):
    service = app.state.workflows
    body = WorkflowCreate.model_validate(
        {"name": "Recoverable", "document": document, "write_scope": {"scope": "user"}}
    )
    original = service.mutations.apply

    async def interrupted(*args):
        raise RuntimeError("Simulated shutdown before the source write")

    monkeypatch.setattr(service.mutations, "apply", interrupted)
    with pytest.raises(RuntimeError):
        await service.create(body, "recover")
    monkeypatch.setattr(service.mutations, "apply", original)
    await service.recover()
    recovered = await service.create(body, "recover")
    assert recovered.status_code == 201
    assert await asyncio.to_thread(Path(recovered.body["source"]["path"]).is_file)
    assert (await service.get(recovered.body["id"])).name == "Recoverable"


async def test_metadata_patch_does_not_replace_a_corrupted_source_with_old_document(
    client, document
):
    created = await create(client, document)
    source = Path(created.json()["source"]["path"])
    await asyncio.to_thread(source.write_text, "unfinished: [", encoding="utf-8")
    current = await client.get(created.headers["Location"])
    response = await client.patch(
        created.headers["Location"],
        headers={"If-Match": current.headers["ETag"]},
        json={"name": "New title"},
    )
    assert response.status_code == 409
    assert await asyncio.to_thread(source.read_text, encoding="utf-8") == "unfinished: ["


async def test_referenced_workflow_source_cannot_be_deleted(client, document):
    child = await create(client, document)
    document["id"] = "parent"
    document["nodes"]["summarize"]["workflow_ref"] = child.json()["id"]
    assert (await create(client, document, key="parent")).status_code == 201
    response = await client.delete(
        child.headers["Location"], headers={"If-Match": child.headers["ETag"]}
    )
    assert response.status_code == 409
    assert (await client.get(child.headers["Location"])).status_code == 200
