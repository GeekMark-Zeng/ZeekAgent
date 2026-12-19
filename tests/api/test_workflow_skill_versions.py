"""Workflow publication freezes skill assets and retains their dependency references."""

from pathlib import Path

from sqlalchemy import select

from tests.api.test_skills import body
from tests.api.test_skills import skills as skills
from tests.api.test_workflow_conversion import document as document
from tests.api.test_workflows import create
from tests.application.test_workflow_dependencies import agent_document as agent_document
from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.workflow_versions import (
    WorkflowVersionRepository,
)


async def test_skill_asset_changes_produce_a_new_version_and_preserve_old_assets(
    skills, agent_document
):
    app, client, _ = skills
    created = await client.post("/api/v1/skills", json=body(), headers={"Idempotency-Key": "skill"})
    assert created.status_code == 201, created.text
    skill = created.json()
    path = Path(skill["source"]["path"]).parent / "asset.txt"
    path.write_bytes(b"ORIGINAL RESOURCE")
    agent = await client.post(
        "/api/v1/agents",
        headers={"Idempotency-Key": "agent"},
        json={
            "write_scope": {"scope": "user"},
            "definition": {
                "name": "zeekagent",
                "type": "main",
                "extends": "builtin",
                "skills": ["example"],
            },
        },
    )
    assert agent.status_code == 201, agent.text
    agent_document["nodes"]["draft"].update(
        agent_ref=agent.json()["id"], tools=["read_file", "use_skill"]
    )
    response = await create(client, agent_document, enabled=True)
    assert response.status_code == 201, response.text
    workflow = response.json()
    repository = WorkflowVersionRepository(app.state.connections.business)
    first, dependencies = await repository.get(workflow["id"], workflow["current_version_id"])
    captured = dependencies.skills["draft"][0]
    assert captured.skill.id == skill["id"]
    assert captured.skill.definition.body == body()["definition"]["body"]
    async with app.state.connections.business.engine.connect() as connection:
        asset = await connection.scalar(
            select(artifacts.c.snapshot_json).where(
                artifacts.c.snapshot_json["origin"]["workflow_version_id"].as_string() == first.id
            )
        )
    assert asset is not None
    path.write_bytes(b"CHANGED RESOURCE")
    changed = await client.post(
        f"/api/v1/workflows/{workflow['id']}/versions",
        headers={"Idempotency-Key": "asset-version", "If-Match": f'"{workflow["version"]}"'},
        json={"source": {"format": "json", "document": agent_document}},
    )
    assert changed.status_code == 201, changed.text
    second, second_dependencies = await repository.get(workflow["id"], changed.json()["id"])
    assert second.id != first.id
    assert second.compiled_graph_digest != first.compiled_graph_digest
    assert second.resource_digests != first.resource_digests
    assert second_dependencies.skills["draft"][0].resources != captured.resources
    assert (
        await client.get(f"/api/v1/artifacts/{asset['id']}/content")
    ).content == b"ORIGINAL RESOURCE"
    reread, old_dependencies = await repository.get(workflow["id"], first.id)
    assert reread == first and old_dependencies == dependencies
    current = (await client.get(f"/api/v1/skills/{skill['id']}")).json()
    deleted = await client.delete(
        f"/api/v1/skills/{skill['id']}", headers={"If-Match": f'"{current["version"]}"'}
    )
    assert deleted.status_code == 409, deleted.text
    assert first.id in deleted.json()["error"]["details"]["workflow_version_ids"]


async def test_workflow_skill_capture_enforces_a_combined_byte_limit(skills, agent_document):
    _, client, settings = skills
    settings.installations.max_package_bytes = 4000
    for name in ("first", "second"):
        request = body(name)
        request["definition"]["body"] = "x" * 2000
        response = await client.post(
            "/api/v1/skills", json=request, headers={"Idempotency-Key": name}
        )
        assert response.status_code == 201, response.text
    agent = await client.post(
        "/api/v1/agents",
        headers={"Idempotency-Key": "agent"},
        json={
            "write_scope": {"scope": "user"},
            "definition": {
                "name": "zeekagent",
                "type": "main",
                "extends": "builtin",
                "skills": ["first", "second"],
            },
        },
    )
    assert agent.status_code == 201, agent.text
    agent_document["nodes"]["draft"].update(agent_ref=agent.json()["id"], tools=["use_skill"])
    result = await create(client, agent_document, enabled=True)
    assert result.status_code == 413, result.text
    assert "combined skill content" in result.text
    assert (await client.get("/api/v1/workflows")).json()["items"] == []
