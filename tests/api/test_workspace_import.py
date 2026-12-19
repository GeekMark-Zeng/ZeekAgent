"""Portable imports retain their frozen source and resume data steps without duplicate resources."""

from pathlib import Path

import pytest
import yaml

from tests.api.contracts import assert_design_schema
from tests.api.test_exports import app as app
from tests.api.test_exports import client as client
from tests.api.test_exports import message
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workspace_export import accept as export
from tests.api.test_workspace_export import workspace as workspace
from tests.persistence.test_workflow_versions import approval_document as approval_document
from tests.session_seeds import seed_session


async def export_source(app, client, workspace_id, selection):
    accepted = await export(client, workspace_id, selection)
    assert accepted.status_code == 202, accepted.text
    lease = await app.state.jobs.claim_next({"workspace_export"})
    result = await app.state.workspace_exports.execute(lease)
    await app.state.jobs.finish(lease, "succeeded", result=result)
    return result.artifact_id


async def accept(client, target, archive, selection, key="import", **options):
    return await client.post(
        f"/api/v1/workspaces/{target}/imports",
        headers={"Idempotency-Key": key},
        json={
            "source_ref": {"kind": "artifact", "artifact_id": archive},
            "selection": selection,
            **options,
        },
    )


async def execute(app):
    lease = await app.state.jobs.claim_next({"workspace_import"})
    result = await app.state.workspace_imports.execute(lease)
    job = await app.state.jobs.finish(
        lease, "succeeded", result=result, publish=app.state.workspace_imports.publish
    )
    return lease, job


@pytest.fixture
async def target(client, tmp_path):
    root = tmp_path / "destination"
    root.mkdir()
    response = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(root)},
        headers={"Idempotency-Key": "destination"},
    )
    assert response.status_code == 201, response.text
    return root, response.json()["id"]


async def test_all_six_categories_import_as_data_and_disabled_declarations(
    app, client, workspace, target, approval_document
):
    root, source_id = workspace
    target_root, destination = target
    (root / ".zeek" / "workflows").mkdir(parents=True)
    (root / ".zeek" / "config.yaml").write_text(
        "settings:\n  context: {tool_preview_chars: 1200}\n", encoding="utf-8"
    )
    (root / ".zeek" / "workflows" / "approval.yaml").write_text(
        yaml.safe_dump(approval_document), encoding="utf-8"
    )
    scope = {"scope": "workspace", "workspace_id": source_id}
    created = await client.post(
        "/api/v1/skills",
        headers={"Idempotency-Key": "skill"},
        json={
            "definition": {
                "name": "portable",
                "description": "Portable",
                "body": "Read sample.txt",
            },
            "write_scope": scope,
        },
    )
    assert created.status_code == 201, created.text
    (Path(created.json()["source"]["path"]).parent / "sample.txt").write_text(
        "Resource bytes", encoding="utf-8"
    )
    agent = await client.post(
        "/api/v1/agents",
        headers={"Idempotency-Key": "agent"},
        json={
            "definition": {
                "name": "portable-agent",
                "type": "sub",
                "description": "Portable",
                "system_prompt": "Inspect files.",
                "skills": ["portable"],
            },
            "write_scope": scope,
        },
    )
    assert agent.status_code == 201, agent.text
    session = await seed_session(
        client,
        json={"workspace_id": source_id, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "session"},
    )
    assert session.status_code == 201, session.text
    await message(app, session.json()["id"], "Portable answer")
    memory = await client.post(
        "/api/v1/memories",
        json={
            "scope": "workspace",
            "workspace_id": source_id,
            "content": "Preserve this decision",
            "category": "decision",
            "never_forget": True,
        },
        headers={"Idempotency-Key": "memory"},
    )
    assert memory.status_code == 201, memory.text
    selection = ["configuration", "sessions", "memories", "skills", "agents", "workflows"]
    archive = await export_source(app, client, source_id, selection)
    accepted = await accept(client, destination, archive, selection)
    assert accepted.status_code == 202, accepted.text
    assert (await accept(client, destination, archive, selection)).json() == accepted.json()
    (root / ".zeek" / "config.yaml").write_text("settings: {}\n", encoding="utf-8")
    lease, job = await execute(app)
    assert job.status == "succeeded"
    assert_design_schema("WorkspaceImportJobResult", job.result.model_dump(mode="json"))
    assert job.result.imported_counts == dict.fromkeys(selection, 1)
    assert (
        yaml.safe_load((target_root / ".zeek" / "config.yaml").read_text())["settings"]["context"][
            "tool_preview_chars"
        ]
        == 1200
    )
    skills = (await client.get("/api/v1/skills", params={"workspace_id": destination})).json()[
        "items"
    ]
    skill = next(item for item in skills if item["definition"]["name"] == "portable")
    assert skill["enabled"] is False
    assert (Path(skill["source"]["path"]).parent / "sample.txt").read_text() == "Resource bytes"
    calls = (await client.get("/api/v1/agents", params={"workspace_id": destination})).json()[
        "items"
    ]
    assert (
        next(item for item in calls if item["definition"]["name"] == "portable-agent")["enabled"]
        is False
    )
    workflows = (
        await client.get("/api/v1/workflows", params={"workspace_id": destination})
    ).json()["items"]
    assert workflows[0]["enabled"] is False and workflows[0]["current_version_id"] is None
    restored_sessions = (
        await client.get("/api/v1/sessions", params={"workspace_id": destination})
    ).json()["items"]
    assert len(restored_sessions) == 1 and restored_sessions[0]["id"] != session.json()["id"]
    messages = (await client.get(f"/api/v1/sessions/{restored_sessions[0]['id']}/messages")).json()[
        "items"
    ]
    assert messages[0]["content_blocks"][0]["text"] == "Portable answer"
    facts = (
        await client.get(
            "/api/v1/memories", params={"scope": "workspace", "workspace_id": destination}
        )
    ).json()["items"]
    assert facts[0]["content"] == "Preserve this decision" and facts[0]["never_forget"] is True
    assert facts[0]["id"] != memory.json()["id"]
    assert (
        await app.state.workspace_imports.execute(lease)
    ).imported_counts == job.result.imported_counts


async def test_import_conflicts_are_explicit_and_renaming_keeps_existing_skill(
    app, client, workspace, target
):
    root, source_id = workspace
    _, destination = target
    for identifier, key in ((source_id, "source-skill"), (destination, "existing-skill")):
        response = await client.post(
            "/api/v1/skills",
            headers={"Idempotency-Key": key},
            json={
                "definition": {"name": "same", "description": "Same", "body": key},
                "write_scope": {"scope": "workspace", "workspace_id": identifier},
            },
        )
        assert response.status_code == 201, response.text
    archive = await export_source(app, client, source_id, ["skills"])
    assert (await accept(client, destination, archive, ["skills"])).status_code == 409
    accepted = await accept(
        client, destination, archive, ["skills"], key="rename", conflict_policy="rename"
    )
    assert accepted.status_code == 202, accepted.text
    await execute(app)
    values = (await client.get("/api/v1/skills", params={"workspace_id": destination})).json()[
        "items"
    ]
    assert (
        next(item for item in values if item["definition"]["name"] == "same")["definition"]["body"]
        == "existing-skill"
    )
    renamed = next(item for item in values if item["definition"]["name"].startswith("same-import-"))
    assert renamed["definition"]["body"] == "source-skill" and renamed["enabled"] is False


async def test_selection_must_exist_in_frozen_source(app, client, workspace, target):
    _, source_id = workspace
    _, destination = target
    archive = await export_source(app, client, source_id, ["sessions"])
    rejected = await accept(client, destination, archive, ["memories"])
    assert rejected.status_code == 422, rejected.text


async def test_recovery_reuses_declaration_and_memory_steps_and_publishes_history_once(
    app, client, workspace, target
):
    _, source_id = workspace
    _, destination = target
    session = await seed_session(
        client,
        json={"workspace_id": source_id, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "session"},
    )
    await message(app, session.json()["id"], "Survive restart")
    memory = await client.post(
        "/api/v1/memories",
        json={
            "scope": "workspace",
            "workspace_id": source_id,
            "content": "One imported fact",
            "category": "decision",
        },
        headers={"Idempotency-Key": "memory"},
    )
    assert memory.status_code == 201, memory.text
    archive = await export_source(app, client, source_id, ["sessions", "memories"])
    accepted = await accept(client, destination, archive, ["sessions", "memories"])
    assert accepted.status_code == 202, accepted.text
    first = await app.state.jobs.claim_next({"workspace_import"})
    result = await app.state.workspace_imports.execute(first)

    async def interrupted(transaction, lease, value):
        await app.state.workspace_imports.publish(transaction, lease, value)
        raise OSError("Publication response interrupted")

    with pytest.raises(OSError):
        await app.state.jobs.finish(first, "succeeded", result=result, publish=interrupted)
    current = (await client.get("/api/v1/sessions", params={"workspace_id": destination})).json()[
        "items"
    ]
    assert current == []
    await app.state.jobs.recover_interrupted()
    resumed, completed = await execute(app)
    assert resumed.job.id == first.job.id and resumed.token != first.token
    assert completed.result.imported_counts == {"sessions": 1, "memories": 1}
    facts = (
        await client.get(
            "/api/v1/memories", params={"scope": "workspace", "workspace_id": destination}
        )
    ).json()["items"]
    assert len(facts) == 1
    history = (await client.get("/api/v1/sessions", params={"workspace_id": destination})).json()[
        "items"
    ]
    assert len(history) == 1


async def test_destination_configuration_change_after_admission_is_preserved(
    app, client, workspace, target
):
    root, source_id = workspace
    destination_root, destination = target
    (root / ".zeek").mkdir()
    (root / ".zeek" / "config.yaml").write_text(
        "settings:\n  context: {tool_preview_chars: 1200}\n", encoding="utf-8"
    )
    archive = await export_source(app, client, source_id, ["configuration"])
    assert (await accept(client, destination, archive, ["configuration"])).status_code == 202
    (destination_root / ".zeek").mkdir()
    target_path = destination_root / ".zeek" / "config.yaml"
    target_path.write_text("settings:\n  context: {tool_preview_chars: 2400}\n", encoding="utf-8")
    lease = await app.state.jobs.claim_next({"workspace_import"})
    from zeekagent.domain.errors import ServiceError

    with pytest.raises(ServiceError) as conflict:
        await app.state.workspace_imports.execute(lease)
    assert conflict.value.status_code == 409
    assert (
        yaml.safe_load(target_path.read_text())["settings"]["context"]["tool_preview_chars"] == 2400
    )


async def test_all_workflow_node_types_import_without_activating_or_binding_external_models(
    app, client, workspace, target, document
):
    root, source_id = workspace
    _, destination = target
    folder = root / ".zeek" / "workflows"
    folder.mkdir(parents=True)
    (folder / "all-nodes.yaml").write_text(yaml.safe_dump(document), encoding="utf-8")
    archive = await export_source(app, client, source_id, ["workflows"])
    accepted = await accept(client, destination, archive, ["workflows"])
    assert accepted.status_code == 202, accepted.text
    _, job = await execute(app)
    assert job.result.imported_counts == {"workflows": 1}
    values = (await client.get("/api/v1/workflows", params={"workspace_id": destination})).json()[
        "items"
    ]
    assert set(values[0]["node_types"]) == {"agent", "branch", "approval", "mcp_tool", "subgraph"}
    assert values[0]["enabled"] is False


async def test_project_agent_import_can_override_builtin_and_expands_inheritance(
    app, client, workspace, target
):
    _, source_id = workspace
    _, destination = target
    response = await client.post(
        "/api/v1/agents",
        headers={"Idempotency-Key": "plan-override"},
        json={
            "definition": {
                "name": "zeekagent",
                "type": "main",
                "extends": "builtin",
                "system_prompt": "Create a scoped plan.",
            },
            "write_scope": {"scope": "workspace", "workspace_id": source_id},
        },
    )
    assert response.status_code == 201, response.text
    archive = await export_source(app, client, source_id, ["agents"])
    accepted = await accept(client, destination, archive, ["agents"])
    assert accepted.status_code == 202, accepted.text
    await execute(app)
    values = (await client.get("/api/v1/agents", params={"workspace_id": destination})).json()[
        "items"
    ]
    imported = next(item for item in values if item["source"]["scope_id"] == destination)
    assert imported["definition"]["name"] == "zeekagent" and imported["enabled"] is False
    assert "extends" not in imported["definition"]
    assert imported["definition"]["system_prompt"] == "Create a scoped plan."
    assert "write_file" in imported["definition"]["tools"]
