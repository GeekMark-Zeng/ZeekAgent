"""Native SQLite semantic retrieval rereads authoritative facts after remote embedding work."""

import asyncio
import json

import httpx
import httpx2
import pytest

from tests.api.test_memories import remember, search
from tests.integrations.test_models import binding
from zeekagent.config import AppSettings
from zeekagent.modules.service.bootstrap import create_app


@pytest.fixture
async def semantic(tmp_path, request):
    calls = []
    gate = {"paused": False, "entered": asyncio.Event(), "release": asyncio.Event()}
    definition = binding("openai_chat").provider.model_dump(mode="json")
    definition["embedding_profile"] = {
        "base_url": "https://embedding.example/v1",
        "model": "embedding",
        "dimensions": 2,
    }
    document = {
        "settings": {"memory": {"embedding_provider_ref": "test"}},
        "providers": {"test": {"enabled": True, "definition": definition}},
    }
    path = tmp_path / "config.yaml"
    path.write_text(json.dumps(document), encoding="utf-8")

    async def respond(request):
        if gate.get("fail"):
            return httpx2.Response(503, json={"error": {"message": "Private upstream details"}})
        payload = json.loads(request.content)
        calls.append(payload)
        values = payload["input"]
        values = values if isinstance(values, list) else [values]
        if gate["paused"] and values == [gate.get("text", "feline")]:
            gate["entered"].set()
            await gate["release"].wait()
        return httpx2.Response(
            200,
            json={
                "object": "list",
                "model": "embedding",
                "data": [
                    {
                        "index": index,
                        "object": "embedding",
                        "embedding": [1.0, 0.0]
                        if "cat" in value or "feline" in value
                        else [0.0, 1.0],
                    }
                    for index, value in enumerate(values)
                ],
                "usage": {"prompt_tokens": 3, "total_tokens": 3},
            },
        )

    app = create_app(
        AppSettings(
            data_dir=tmp_path,
            events={"retention_check_seconds": getattr(request, "param", {}).get("interval", 60)},
        ),
        start_executor=getattr(request, "param", {}).get("executor", False),
        model_transport=httpx2.MockTransport(respond),
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client:
            try:
                yield app, client, calls, path, document, gate
            finally:
                gate["release"].set()


async def test_semantic_search_embeds_only_content_and_refreshes_changed_facts(semantic):
    app, client, calls, *_ = semantic
    cat = (await remember(client, content="Prefer cats", key="cats")).json()
    dog = (await remember(client, content="Prefer dogs", key="dogs")).json()
    assert calls == []
    found = await search(client, "feline", mode="semantic")
    assert found.status_code == 200, found.text
    result = found.json()
    assert result["mode"] == "semantic"
    assert result["items"][0]["memory"]["id"] == cat["id"]
    assert result["items"][0]["score"] == pytest.approx(1)
    assert result["usage"]["total_tokens"] == 9
    assert sorted(text for call in calls for text in call["input"]) == [
        "Prefer cats",
        "Prefer dogs",
        "feline",
    ]
    before = len(calls)
    assert (await search(client, "feline")).status_code == 200
    assert len(calls) == before + 1
    changed = await client.patch(
        f"/api/v1/memories/{cat['id']}",
        json={"content": "Prefer birds"},
        headers={"If-Match": '"1"'},
    )
    assert changed.status_code == 200, changed.text
    revised = (await search(client, "feline")).json()
    current = next(item["memory"] for item in revised["items"] if item["memory"]["id"] == cat["id"])
    assert current["content"] == "Prefer birds" and current["version"] == 2
    assert "Prefer birds" in calls[-2]["input"]
    assert (
        await client.delete(f"/api/v1/memories/{cat['id']}", headers={"If-Match": '"2"'})
    ).status_code == 204
    assert [item["memory"]["id"] for item in (await search(client, "feline")).json()["items"]] == [
        dog["id"]
    ]


async def test_explicit_keyword_search_does_not_send_embedding_requests(semantic):
    _, client, calls, *_ = semantic
    await remember(client, content="Prefer cats")
    found = await search(client, "cats", mode="keyword")
    assert found.status_code == 200 and found.json()["mode"] == "keyword"
    assert len(found.json()["items"]) == 1 and calls == []


async def test_deleting_a_memory_during_embedding_does_not_return_the_stale_index(semantic):
    _, client, _, _, _, gate = semantic
    value = (await remember(client, content="Prefer cats")).json()
    assert (await search(client, "feline")).status_code == 200
    gate["paused"] = True
    pending = asyncio.create_task(search(client, "feline"))
    try:
        await asyncio.wait_for(gate["entered"].wait(), 5)
        deleted = await client.delete(
            f"/api/v1/memories/{value['id']}", headers={"If-Match": '"1"'}
        )
        assert deleted.status_code == 204
    finally:
        gate["release"].set()
    found = await asyncio.wait_for(pending, 5)
    assert found.status_code == 200 and found.json()["items"] == []


async def test_semantic_retrieval_shares_top_k_and_embeds_query_once_for_both_scopes(
    semantic, tmp_path
):
    app, client, calls, *_ = semantic
    await remember(client, content="Prefer dogs")
    root = tmp_path / "project"
    root.mkdir()
    workspace = (
        await client.post(
            "/api/v1/workspaces",
            json={"root_path": str(root)},
            headers={"Idempotency-Key": "workspace"},
        )
    ).json()
    project = (
        await remember(
            client,
            content="Prefer cats",
            key="project",
            scope="workspace",
            workspace_id=workspace["id"],
        )
    ).json()
    found = await app.state.memories.relevant("feline", workspace["id"], 1)
    assert [item.id for item in found] == [project["id"]]
    assert [text for call in calls for text in call["input"]].count("feline") == 1
    user = (await search(client, "feline")).json()
    assert len(user["items"]) == 1 and user["items"][0]["memory"]["scope"] == "user"


async def test_changing_embedding_model_rebuilds_a_separate_index(semantic):
    _, client, calls, path, document, _ = semantic
    await remember(client, content="Prefer cats")
    assert (await search(client, "feline")).status_code == 200
    count = len(calls)
    document["providers"]["test"]["definition"]["embedding_profile"]["model"] = "embedding-v2"
    path.write_text(json.dumps(document), encoding="utf-8")
    assert (await search(client, "feline")).status_code == 200
    assert len(calls) == count + 2
    assert all(item["model"] == "embedding-v2" for item in calls[count:])


async def test_configured_embedding_provider_cannot_be_deleted(semantic):
    app, client, *_ = semantic
    provider = await app.state.memories.semantic.selected()
    response = await client.delete(
        f"/api/v1/providers/{provider.id}", headers={"If-Match": f'"{provider.version}"'}
    )
    assert response.status_code == 409


async def test_embedding_failure_is_explicit_and_keyword_search_remains_available(semantic):
    _, client, _, _, _, gate = semantic
    await remember(client, content="Prefer cats")
    assert (await search(client, "feline")).status_code == 200
    gate["fail"] = True
    failed = await search(client, "feline")
    assert failed.status_code == 503
    assert "Private upstream details" not in failed.text
    keyword = await search(client, "cats", mode="keyword")
    assert keyword.status_code == 200 and len(keyword.json()["items"]) == 1


async def test_workspace_semantic_search_never_embeds_or_returns_coordination_knowledge(semantic):
    from tests.api.test_hyperagent_memories import remember as remember_preference
    from tests.api.test_hyperagent_objectives import enable_coordination
    from tests.api.test_memory_retrieval import workspace

    app, client, calls, path, _, _ = semantic
    await enable_coordination(client)
    epoch = (await client.get("/api/v1/hyperagent")).json()["database_epoch"]
    _, private = await remember_preference(
        client, epoch, "Keep PRIVATE_DOCK_657 in cargo reports.", "private"
    )
    space = await workspace(client, path.parent / "project", "space")
    ordinary = await remember(client, content="Cargo manifest counts.", workspace_id=space)
    assert ordinary.status_code == 201
    result = await client.post(
        "/api/v1/memory-search",
        json={"scope": "workspace", "workspace_id": space, "query": "cargo", "mode": "semantic"},
    )
    assert result.status_code == 200 and [r["memory"]["id"] for r in result.json()["items"]] == [
        ordinary.json()["id"]
    ]
    assert calls and "PRIVATE_DOCK_657" not in json.dumps(calls)
    assert (await client.get(f"/api/v1/memories/{private['id']}")).status_code == 404
    assert (
        await client.get(f"/api/v1/hyperagent/memories/{ordinary.json()['id']}")
    ).status_code == 404
    assert [
        m.id for m in await app.state.memories.relevant("cargo", space, 10, keyword_only=True)
    ] == [ordinary.json()["id"]]
