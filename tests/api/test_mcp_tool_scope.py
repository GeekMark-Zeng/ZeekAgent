"""Session-filtered MCP catalogs are read-only, scope-bound, stable paginated views."""

from tests.api.test_approvals import decide
from tests.api.test_mcp_connections import connect, finish_connection, wait_review
from tests.api.test_mcp_connections import connections_api as connections_api
from tests.session_seeds import seed_session


async def test_session_tool_filter_requires_its_own_connection_and_freezes_paging(connections_api):
    app, client, resource, session, sent, server = connections_api

    @server.tool
    def second_tool() -> str:
        """Return another catalog entry."""
        return "second"

    await connect(connections_api)
    review = await wait_review(connections_api)
    assert (await decide(client, review)).status_code == 200
    connection = await finish_connection(connections_api)
    other = await seed_session(
        client,
        json={"workspace_id": None, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "other-session"},
    )
    assert other.status_code == 201
    path = f"/api/v1/mcp-servers/{resource['id']}/tools"
    initial_requests = len(sent)
    filtered = await client.get(path, params={"session_id": other.json()["id"]})
    assert filtered.status_code == 200
    assert filtered.json()["items"] == []
    assert (await client.get(path, params={"session_id": "missing"})).status_code == 404
    assert (await client.get(path, params={"session_id": ""})).status_code == 422
    first = await client.get(path, params={"session_id": session["id"], "limit": 1})
    assert first.status_code == 200
    assert len(first.json()["items"]) == 1
    cursor = first.json()["next_cursor"]
    assert cursor
    assert (
        await client.get(
            path, params={"session_id": other.json()["id"], "limit": 1, "cursor": cursor}
        )
    ).status_code == 400
    assert len(sent) == initial_requests
    await app.state.mcp_connections.close(resource["id"], session["id"], connection.version)
    assert (await client.get(path, params={"session_id": session["id"]})).json()["items"] == []
    remaining = await client.get(
        path, params={"session_id": session["id"], "limit": 1, "cursor": cursor}
    )
    assert remaining.status_code == 200
    assert {first.json()["items"][0]["name"], remaining.json()["items"][0]["name"]} == {
        "ping",
        "second_tool",
    }
    assert len((await client.get(path)).json()["items"]) == 2
