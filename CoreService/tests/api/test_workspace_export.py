"""Workspace exports freeze authoritative data and complete portable source bytes."""

import io
import json
import zipfile
from pathlib import Path

import pytest
import yaml
from jsonschema import Draft202012Validator

from tests.api.contracts import assert_design_schema
from tests.api.test_artifacts import PNG, upload
from tests.api.test_exports import app as app
from tests.api.test_exports import client as client
from tests.api.test_exports import message
from tests.api.test_workflow_conversion import document as document
from tests.persistence.test_workflow_versions import approval_document as approval_document
from tests.session_seeds import seed_session
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.workspace_transfer import WorkspaceBundle
from zeekagent.modules.service.internal.integrations.workspace_bundle import read_bundle
from zeekagent.modules.storage.internal.application.history import HistoryService


def test_published_workspace_contract_matches_the_serialized_bundle():
    path = Path(__file__).parents[3] / "Docs/reference/api/workspace-bundle.schema.json"
    assert json.loads(path.read_text(encoding="utf-8")) == WorkspaceBundle.model_json_schema(
        mode="serialization"
    )


@pytest.fixture
async def workspace(client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    response = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(root)},
        headers={"Idempotency-Key": "workspace"},
    )
    assert response.status_code == 201, response.text
    return root, response.json()["id"]


async def accept(client, identifier, selection, key="export"):
    return await client.post(
        f"/api/v1/workspaces/{identifier}/exports",
        json={"selection": selection},
        headers={"Idempotency-Key": key},
    )


async def execute(app):
    lease = await app.state.jobs.claim_next({"workspace_export"})
    result = await app.state.workspace_exports.execute(lease)
    job = await app.state.jobs.finish(lease, "succeeded", result=result)
    assert job.artifact_ids == [result.artifact_id]
    assert_design_schema("WorkspaceExportJobResult", result.model_dump(mode="json"))
    _, data = await app.state.artifacts.content(result.artifact_id)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    read_bundle(files)
    return json.loads(files["workspace.json"]), files


async def test_history_images_and_memory_are_frozen_at_acceptance(app, client, workspace):
    _, identifier = workspace
    session = await seed_session(
        client,
        json={
            "workspace_id": identifier,
            "execution_mode": "trusted_local",
            "reasoning_effort": "high",
        },
        headers={"Idempotency-Key": "session"},
    )
    assert session.status_code == 201, session.text
    session_id = session.json()["id"]
    await message(app, session_id, "Before export")
    image = (await upload(client, PNG, media="image/png")).json()
    async with app.state.connections.business.transaction() as transaction:
        await HistoryService(app.state.connections.business).record_message(
            transaction, session_id, "user", [ContentBlock(type="image", artifact_id=image["id"])]
        )
    memory = await client.post(
        "/api/v1/memories",
        json={
            "scope": "workspace",
            "workspace_id": identifier,
            "content": "Keep the public contract",
            "category": "constraint",
            "never_forget": True,
        },
        headers={"Idempotency-Key": "memory"},
    )
    assert memory.status_code == 201, memory.text
    accepted = await accept(client, identifier, ["sessions", "memories"])
    assert accepted.status_code == 202, accepted.text
    await message(app, session_id, "After export")
    changed = await client.patch(
        f"/api/v1/memories/{memory.json()['id']}",
        json={"content": "Later memory"},
        headers={"If-Match": '"1"'},
    )
    assert changed.status_code == 200, changed.text
    assert (await accept(client, identifier, ["sessions", "memories"])).json() == accepted.json()
    document, files = await execute(app)
    assert document["sessions"][0]["session"]["reasoning_effort"] == "high"
    schema = json.loads(
        (Path(__file__).parents[3] / "Docs/reference/api/workspace-bundle.schema.json").read_text(
            encoding="utf-8"
        )
    )
    Draft202012Validator(schema).validate(document)
    text = files["workspace.json"].decode()
    assert "Before export" in text and "After export" not in text and "Later memory" not in text
    assert document["memories"][0]["never_forget"] is True
    assert files["artifacts/" + image["digest"][7:]] == PNG


async def test_skill_resource_bytes_and_agent_definition_are_portable(app, client, workspace):
    _, identifier = workspace
    scope = {"scope": "workspace", "workspace_id": identifier}
    skill = await client.post(
        "/api/v1/skills",
        json={
            "definition": {
                "name": "portable",
                "description": "Portable helper",
                "body": "Read resources/example.txt.",
            },
            "write_scope": scope,
        },
        headers={"Idempotency-Key": "skill"},
    )
    assert skill.status_code == 201, skill.text
    root = Path(skill.json()["source"]["path"]).parent
    (root / "resources").mkdir()
    (root / "resources" / "example.txt").write_text("Portable bytes", encoding="utf-8")
    agent = await client.post(
        "/api/v1/agents",
        json={
            "definition": {
                "name": "portable-agent",
                "type": "sub",
                "description": "Portable",
                "system_prompt": "Inspect files.",
                "tools": ["read_file"],
            },
            "write_scope": scope,
        },
        headers={"Idempotency-Key": "agent"},
    )
    assert agent.status_code == 201, agent.text
    accepted = await accept(client, identifier, ["skills", "agents"])
    assert accepted.status_code == 202, accepted.text
    document, files = await execute(app)
    assert document["agents"][0]["definition"]["system_prompt"] == "Inspect files."
    descriptor = next(
        item
        for item in document["skills"][0]["files"]
        if item["path"].endswith("resources/example.txt")
    )
    assert files[descriptor["path"]] == b"Portable bytes"


async def test_configuration_export_strips_provider_credential_references(app, client, workspace):
    root, identifier = workspace
    (root / ".zeek").mkdir(exist_ok=True)
    (root / ".zeek" / "config.yaml").write_text(
        json.dumps(
            {
                "providers": {
                    "local": {
                        "id": "provider-old",
                        "enabled": True,
                        "definition": {
                            "name": "local",
                            "protocol": "openai_chat",
                            "base_url": "http://localhost:9999/v1",
                            "credential_ref": "credential-private",
                            "model_profiles": [],
                        },
                    }
                }
            }
        ),
        encoding="utf-8",
    )
    accepted = await accept(client, identifier, ["configuration"])
    assert accepted.status_code == 202, accepted.text
    document, files = await execute(app)
    assert b"credential-private" not in files["workspace.json"]
    provider = document["configuration"]["providers"]["local"]
    assert provider["id"] is None and provider["enabled"] is False


async def test_export_rejects_empty_duplicate_and_missing_workspace_selections(client, workspace):
    _, identifier = workspace
    assert (await accept(client, identifier, [])).status_code == 422
    assert (await accept(client, identifier, ["sessions", "sessions"])).status_code == 422
    assert (await accept(client, "missing", ["sessions"])).status_code == 404


async def test_workflow_schema_aliases_roundtrip_without_compiling_sources(
    app, client, workspace, approval_document
):
    root, identifier = workspace
    folder = root / ".zeek" / "workflows"
    folder.mkdir(parents=True)
    (folder / "approval.yaml").write_text(yaml.safe_dump(approval_document), encoding="utf-8")
    accepted = await accept(client, identifier, ["workflows"])
    assert accepted.status_code == 202, accepted.text
    value, files = await execute(app)
    imported = read_bundle(files)
    assert imported.workflows[0].document.id == "approval"
    assert value["workflows"][0]["document"]["$defs"] == approval_document["$defs"]
    resources = (await client.get("/api/v1/workflows", params={"workspace_id": identifier})).json()
    assert resources["items"][0]["current_version_id"] is None


@pytest.mark.parametrize(
    "mutation", ["extra_file", "artifact_bytes", "cross_workspace", "duplicate_session"]
)
async def test_workspace_bundle_rejects_inconsistent_manifest_and_bytes(
    app, client, workspace, mutation
):
    from zeekagent.domain.errors import ServiceError

    _, identifier = workspace
    session = await seed_session(
        client,
        json={"workspace_id": identifier, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "session"},
    )
    image = (await upload(client, PNG, media="image/png")).json()
    async with app.state.connections.business.transaction() as transaction:
        await HistoryService(app.state.connections.business).record_message(
            transaction,
            session.json()["id"],
            "user",
            [ContentBlock(type="image", artifact_id=image["id"])],
        )
    assert (await accept(client, identifier, ["sessions"])).status_code == 202
    value, files = await execute(app)
    if mutation == "extra_file":
        files["unselected.txt"] = b"Unexpected"
    elif mutation == "artifact_bytes":
        files["artifacts/" + image["digest"][7:]] = b"Wrong bytes"
    elif mutation == "cross_workspace":
        value["sessions"][0]["session"]["workspace_id"] = "other-workspace"
    else:
        value["sessions"].append(value["sessions"][0])
    files["workspace.json"] = json.dumps(value).encode()
    with pytest.raises(ServiceError) as rejected:
        read_bundle(files)
    assert rejected.value.status_code == 422
