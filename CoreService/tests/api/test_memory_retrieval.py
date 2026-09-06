"""Automatic recall combines only user and current-project facts under one stable Top-K."""

import pytest

from tests.api.test_memories import app as app
from tests.api.test_memories import client as client
from tests.api.test_memories import remember


async def workspace(client, path, key):
    path.mkdir()
    response = await client.post(
        "/api/v1/workspaces", json={"root_path": str(path)}, headers={"Idempotency-Key": key}
    )
    assert response.status_code == 201
    return response.json()["id"]


async def test_scoped_recall_merges_users_and_project_without_leaking_other_projects(
    app, client, tmp_path
):
    first = await workspace(client, tmp_path / "first", "first")
    other = await workspace(client, tmp_path / "other", "other")
    user = (await remember(client, content="Python sorting preference.")).json()
    project = (
        await remember(
            client, content="Python sorting project layout.", key="project", workspace_id=first
        )
    ).json()
    await remember(
        client, content="Python sorting other project secret.", key="other", workspace_id=other
    )
    selected = await app.state.memories.relevant("Please implement Python sorting now", first, 5)
    assert {item.id for item in selected} == {user["id"], project["id"]}
    assert [item.id for item in await app.state.memories.relevant("Python sorting", None, 5)] == [
        user["id"]
    ]


async def test_top_k_is_shared_and_duplicate_content_is_injected_once(app, client, tmp_path):
    project = await workspace(client, tmp_path / "project", "project")
    await remember(client, content="Python sorting fact.")
    await remember(client, content="Python sorting fact.", key="duplicate", workspace_id=project)
    await remember(client, content="Python alternative order.", key="other", workspace_id=project)
    selected = await app.state.memories.relevant("Python", project, 2)
    assert len(selected) == 2
    assert len({item.content for item in selected}) == 2
    assert len(await app.state.memories.relevant("Python", project, 1)) == 1
    assert [item.id for item in selected] == [
        item.id for item in await app.state.memories.relevant("Python", project, 2)
    ]


async def test_chinese_recall_and_nonsearchable_query_do_not_require_an_llm(app, client):
    memory = (await remember(client, content="\u6570\u636e\u5e93\u4f7f\u7528 SQLite")).json()
    selected = await app.state.memories.relevant("\u8bf7\u89e3\u91ca\u6570\u636e\u5e93", None, 5)
    assert [item.id for item in selected] == [memory["id"]]
    assert await app.state.memories.relevant("... !!!", None, 5) == []


@pytest.mark.parametrize("status", ["expired", "superseded"])
async def test_recall_excludes_inactive_facts_even_when_permanently_retained(app, client, status):
    memory = (await remember(client, content="Python fact", never_forget=True)).json()
    response = await client.patch(
        f"/api/v1/memories/{memory['id']}",
        headers={"If-Match": '"1"', "Idempotency-Key": "status"},
        json={"status": status},
    )
    assert response.status_code == 200
    assert await app.state.memories.relevant("Python", None, 5) == []
