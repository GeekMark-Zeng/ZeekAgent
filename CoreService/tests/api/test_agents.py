"""Agent resources preserve source overrides, versions, and recoverable YAML writes."""

from pathlib import Path

import pytest

from tests.api.contracts import assert_design_schema


def create(client, name="custom", **kwargs):
    return client.post(
        "/api/v1/agents",
        headers={"Idempotency-Key": name},
        json={
            "definition": {
                "name": name,
                "type": "main",
                "description": "Custom agent",
                "system_prompt": "Use evidence.",
                "tools": ["read_file"],
            },
            "write_scope": {"scope": "user"},
            **kwargs,
        },
    )


def test_builtin_catalog_contains_only_two_main_agents(client):
    response = client.get("/api/v1/agents")
    assert response.status_code == 200, response.text
    page = response.json()
    assert_design_schema("AgentPage", page)
    assert len(page["items"]) == 2
    assert {
        item["definition"]["name"] for item in page["items"] if item["definition"]["type"] == "main"
    } == {"deepbuild", "ultrabuild"}
    assert all(
        item["source"]["scope"] == "builtin" and not item["source"]["writable"]
        for item in page["items"]
    )
    build = next(item for item in page["items"] if item["definition"]["name"] == "deepbuild")
    assert "start_agent_task" in build["effective_tools"]
    assert "read_file" in build["effective_tools"]
    assert "use_skill" in build["effective_tools"]
    assert {"git_commit", "git_push", "git_pull", "run_workflow", "remember_memory"} <= set(
        build["effective_tools"]
    )
    assert not any(item["code"] == "unavailable_agent_tools" for item in build["diagnostics"])
    assert not any(
        item["code"] == "unavailable_agent_tools"
        for agent in page["items"]
        for item in agent["diagnostics"]
    )
    reread = client.get(f"/api/v1/agents/{build['id']}")
    assert reread.json() == build
    assert reread.headers["ETag"] == f'"{build["version"]}"'


def test_custom_agent_catalog_distinguishes_registered_tools_from_unknown_tools(client):
    implemented = ["git_commit", "git_push", "git_pull", "run_workflow", "remember_memory"]
    response = create(
        client,
        definition={
            "name": "custom",
            "type": "main",
            "description": "Custom agent",
            "system_prompt": "Use authorized tools.",
            "tools": [*implemented, "not_registered"],
        },
    )
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["effective_tools"] == implemented
    missing = next(
        item for item in body["diagnostics"] if item["code"] == "unavailable_agent_tools"
    )
    assert missing["details"]["tools"] == ["not_registered"]
    reread = client.get(response.headers["Location"])
    assert reread.json() == body and reread.headers["ETag"] == response.headers["ETag"]


def test_inherited_tool_catalog_respects_an_explicit_empty_replacement(client):
    response = create(
        client, "deepbuild", definition={"name": "deepbuild", "type": "main", "extends": "builtin"}
    )
    assert response.status_code == 201, response.text
    assert {"git_commit", "git_push", "git_pull", "run_workflow"} <= set(
        response.json()["effective_tools"]
    )
    updated = client.patch(
        response.headers["Location"],
        headers={"If-Match": response.headers["ETag"]},
        json={
            "definition": {"name": "deepbuild", "type": "main", "extends": "builtin", "tools": []}
        },
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["effective_tools"] == []
    assert updated.json()["diagnostics"] == []
    assert updated.json()["version"] == response.json()["version"] + 1


def test_runtime_openapi_keeps_typed_agent_definition_responses(client):
    schemas = client.get("/openapi.json").json()["components"]["schemas"]
    name = schemas["Agent"]["properties"]["definition"]["$ref"].rsplit("/", 1)[-1]
    definition = schemas[name]
    assert definition["additionalProperties"] is False
    assert definition["properties"]["tools"]["uniqueItems"] is True
    assert {"name", "type"} <= set(definition["required"])


def test_referenced_custom_agent_cannot_be_deleted_until_reference_is_removed(client):
    child = create(
        client,
        "child",
        definition={
            "name": "child",
            "type": "sub",
            "description": "Child",
            "system_prompt": "Read evidence.",
        },
    ).json()
    parent = create(
        client,
        "parent",
        definition={
            "name": "parent",
            "type": "main",
            "description": "Parent",
            "system_prompt": "Coordinate.",
            "delegation": {"enabled": True, "template_refs": ["user:child"]},
        },
    ).json()
    path = f"/api/v1/agents/{child['id']}"
    denied = client.delete(path, headers={"If-Match": f'"{child["version"]}"'})
    assert denied.status_code == 409, denied.text
    assert denied.json()["error"]["details"]["referenced_by"] == [parent["id"]]
    updated = client.patch(
        f"/api/v1/agents/{parent['id']}",
        headers={"If-Match": f'"{parent["version"]}"'},
        json={
            "definition": {
                **parent["definition"],
                "delegation": {"enabled": False, "template_refs": []},
            }
        },
    )
    assert updated.status_code == 200
    assert client.delete(path, headers={"If-Match": f'"{child["version"]}"'}).status_code == 204


def test_explicit_source_reference_blocks_delete_even_when_builtin_fallback_exists(client):
    child = create(
        client,
        "tester",
        definition={
            "name": "tester",
            "type": "sub",
            "description": "Custom template",
            "system_prompt": "Inspect evidence.",
        },
    ).json()
    parent = create(
        client,
        "parent",
        definition={
            "name": "parent",
            "type": "main",
            "description": "Parent",
            "system_prompt": "Coordinate.",
            "delegation": {"enabled": True, "template_refs": ["user:tester"]},
        },
    ).json()
    response = client.delete(
        f"/api/v1/agents/{child['id']}", headers={"If-Match": f'"{child["version"]}"'}
    )
    assert response.status_code == 409, response.text
    assert response.json()["error"]["details"]["referenced_by"] == [parent["id"]]


def test_agent_crud_is_versioned_idempotent_and_writes_only_its_source(client, settings):
    created = create(client)
    assert created.status_code == 201, created.text
    assert_design_schema("Agent", created.json())
    assert create(client).json() == created.json()
    resource = created.json()
    path = Path(resource["source"]["path"])
    assert path.parent == settings.data_dir / "agents"
    assert path.read_text().startswith("name: custom\n")
    assert client.patch(created.headers["Location"], json={"enabled": False}).status_code == 428
    changed = client.patch(
        created.headers["Location"],
        json={"enabled": False},
        headers={"If-Match": created.headers["ETag"]},
    )
    assert changed.status_code == 200, changed.text
    assert changed.json()["enabled"] is False
    assert changed.json()["version"] == resource["version"] + 1
    assert (
        client.delete(
            created.headers["Location"], headers={"If-Match": created.headers["ETag"]}
        ).status_code
        == 412
    )
    assert (
        client.delete(
            created.headers["Location"], headers={"If-Match": changed.headers["ETag"]}
        ).status_code
        == 204
    )
    assert not path.exists()
    assert client.get(created.headers["Location"]).status_code == 404


def test_project_override_replaces_user_tools_and_delete_reveals_lower_source(
    client, settings, tmp_path
):
    base = create(
        client,
        "tester",
        definition={
            "name": "tester",
            "type": "sub",
            "description": "Custom template",
            "system_prompt": "Inspect evidence.",
            "tools": ["read_file"],
        },
    )
    assert base.status_code == 201, base.text
    root = tmp_path / "project"
    root.mkdir()
    workspace = client.post(
        "/api/v1/workspaces",
        headers={"Idempotency-Key": "workspace"},
        json={"root_path": str(root)},
    ).json()
    folder = root / ".zeek" / "agents"
    folder.mkdir(parents=True)
    path = folder / "tester.yaml"
    path.write_text(
        "name: tester\ntype: sub\ndescription: Custom template\n"
        "system_prompt: Inspect evidence.\ntools: []\n"
    )
    response = client.get("/api/v1/agents", params={"workspace_id": workspace["id"]})
    assert response.status_code == 200, response.text
    selected = next(
        item for item in response.json()["items"] if item["definition"]["name"] == "tester"
    )
    assert selected["source"]["scope"] == "workspace_zeek"
    assert selected["definition"] == {
        "name": "tester",
        "type": "sub",
        "description": "Custom template",
        "system_prompt": "Inspect evidence.",
        "tools": [],
        "model_ref": None,
        "skills": [],
        "delegation": {"enabled": False, "template_refs": []},
        "permission": "workspace_full",
        "collaboration_mode": "none",
    }
    assert selected["effective_tools"] == []
    assert (
        client.delete(
            f"/api/v1/agents/{selected['id']}", headers={"If-Match": f'"{selected["version"]}"'}
        ).status_code
        == 204
    )
    fallback = next(
        item
        for item in client.get("/api/v1/agents", params={"workspace_id": workspace["id"]}).json()[
            "items"
        ]
        if item["definition"]["name"] == "tester"
    )
    assert fallback["id"] == base.json()["id"]
    assert fallback["effective_tools"] == ["read_file"]


def test_builtin_can_be_disabled_but_not_rewritten_in_place(client):
    build = next(
        item
        for item in client.get("/api/v1/agents").json()["items"]
        if item["definition"]["name"] == "deepbuild"
    )
    path = f"/api/v1/agents/{build['id']}"
    assert client.delete(path, headers={"If-Match": f'"{build["version"]}"'}).status_code == 403
    disabled = client.patch(
        path, headers={"If-Match": f'"{build["version"]}"'}, json={"enabled": False}
    )
    assert disabled.status_code == 200, disabled.text
    assert client.get(path).json()["enabled"] is False
    assert client.get(path).json()["version"] == disabled.json()["version"]


def test_invalid_changed_source_is_disabled_and_can_be_explicitly_repaired(client):
    created = create(client).json()
    path = Path(created["source"]["path"])
    path.write_text("unknown: bad schema\n")
    current = client.get(f"/api/v1/agents/{created['id']}")
    assert current.status_code == 200, current.text
    assert not current.json()["enabled"]
    assert current.json()["source"]["digest"] != created["source"]["digest"]
    assert "invalid_agent_source" in {d["code"] for d in current.json()["diagnostics"]}
    repaired = client.patch(
        f"/api/v1/agents/{created['id']}",
        headers={"If-Match": current.headers["ETag"]},
        json={"definition": created["definition"]},
    )
    assert repaired.status_code == 200, repaired.text
    assert repaired.json()["enabled"] is True
    assert "Use evidence." in path.read_text()


def test_explicit_disable_survives_repair_of_an_invalid_definition(client):
    created = create(client).json()
    path = Path(created["source"]["path"])
    valid = path.read_bytes()
    path.write_text("invalid: definition\n")
    url = f"/api/v1/agents/{created['id']}"
    current = client.get(url)
    assert current.json()["enabled"] is False
    disabled = client.patch(
        url, json={"enabled": False}, headers={"If-Match": current.headers["ETag"]}
    )
    assert disabled.status_code == 200
    path.write_bytes(valid)
    assert client.get(url).json()["enabled"] is False


def test_new_invalid_project_source_blocks_fallback_without_affecting_other_scopes(
    client, tmp_path
):
    root = tmp_path / "invalid-project"
    root.mkdir()
    workspace = client.post(
        "/api/v1/workspaces",
        headers={"Idempotency-Key": "invalid-workspace"},
        json={"root_path": str(root)},
    ).json()
    folder = root / ".zeek" / "agents"
    folder.mkdir(parents=True)
    (folder / "build.yaml").write_text("name: build\nunknown: invalid\n")
    rejected = client.get("/api/v1/agents", params={"workspace_id": workspace["id"]})
    assert rejected.status_code == 422, rejected.text
    assert client.get("/api/v1/agents").status_code == 200


def test_duplicate_same_layer_names_report_conflict_without_selecting_an_enabled_winner(
    client, settings
):
    folder = settings.data_dir / "agents"
    folder.mkdir()
    for name in ("one.yaml", "two.yaml"):
        (folder / name).write_text(
            "name: tester\ntype: sub\ndescription: Custom template\n"
            "system_prompt: Inspect evidence.\n"
        )
    page = client.get("/api/v1/agents").json()
    tester = next(item for item in page["items"] if item["definition"]["name"] == "tester")
    assert tester["enabled"] is False
    assert "duplicate_agent_source" in {d["code"] for d in tester["diagnostics"]}


def test_enable_toggle_preserves_source_bytes_and_frozen_catalog_pages(client, settings):
    folder = settings.data_dir / "agents"
    folder.mkdir()
    path = folder / "tester.yaml"
    raw = (
        b"# User comment\nname: tester\ntype: sub\ndescription: Custom template\n"
        b"system_prompt: Inspect evidence.\nmodel_ref: custom/model\n"
    )
    path.write_bytes(raw)
    first = client.get("/api/v1/agents", params={"limit": 20}).json()
    tester = next(item for item in first["items"] if item["definition"]["name"] == "tester")
    changed = client.patch(
        f"/api/v1/agents/{tester['id']}",
        headers={"If-Match": f'"{tester["version"]}"'},
        json={"enabled": False},
    )
    assert changed.status_code == 200, changed.text
    assert path.read_bytes() == raw
    current = client.get(f"/api/v1/agents/{tester['id']}").json()
    assert current["version"] == changed.json()["version"]
    frozen = client.get(
        "/api/v1/agents", params={"snapshot_cursor": first["snapshot_cursor"], "limit": 20}
    ).json()
    assert frozen["items"] == first["items"]


def test_source_write_recovers_after_file_publish_without_duplicate_resource(client, monkeypatch):
    service = client.app.state.agents
    original = service.finalize

    async def interrupted(transaction, payload):
        raise OSError("Interrupted database publish")

    monkeypatch.setattr(service, "finalize", interrupted)
    assert create(client).status_code == 500
    monkeypatch.setattr(service, "finalize", original)
    result = create(client)
    assert result.status_code == 201, result.text
    rows = [
        item
        for item in client.get("/api/v1/agents").json()["items"]
        if item["definition"]["name"] == "custom"
    ]
    assert len(rows) == 1 and rows[0]["id"] == result.json()["id"]
    assert rows[0]["version"] == 1


@pytest.mark.parametrize(
    "fields",
    [
        {"extends": None},
        {"tools": ["read_file", "read_file"]},
        {"type": "sub", "sub_agents": ["tester"]},
    ],
)
def test_agent_api_rejects_invalid_definition_branches(client, fields):
    result = create(
        client,
        definition={
            "name": "custom",
            "type": "main",
            "description": "test",
            "system_prompt": "test",
            **fields,
        },
    )
    assert result.status_code == 422
