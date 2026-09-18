"""First use requests a session connection without bypassing startup review."""

import asyncio
import json

import httpx2
import pytest

from tests.api.test_approvals import decide
from tests.api.test_run_execution import create_turn, wait_status
from tests.integrations.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from tests.runtime.test_mcp_tools import ModelTransport
from tests.runtime.test_mcp_tools import connections_api as connections_api
from tests.runtime.test_mcp_tools import mcp_agent as mcp_agent
from tests.session_seeds import seed_session


@pytest.mark.parametrize("connections_api", [{"model_transport": ModelTransport()}], indirect=True)
@pytest.mark.parametrize("existing", [False, True])
async def test_first_tool_use_requests_connection_job_and_preserves_startup_review(
    mcp_agent, existing
):
    fixture, _ = mcp_agent
    app, client, server, original, sent, _ = fixture
    if existing:
        session = original
        connections = (
            await client.get(
                f"/api/v1/mcp-servers/{server['id']}/connections",
                params={"session_id": session["id"]},
            )
        ).json()["items"]
        response = await client.delete(
            f"/api/v1/mcp-servers/{server['id']}/connections",
            params={"session_id": session["id"]},
            headers={"If-Match": f'"{connections[0]["version"]}"'},
        )
        assert response.status_code == 204, response.text
    else:
        session = (
            await seed_session(
                client,
                headers={"Idempotency-Key": "lazy-session"},
                json={"workspace_id": None, "execution_mode": "trusted_local"},
            )
        ).json()
    initial = len(sent)
    accepted = (await create_turn(client, session["id"], "lazy-tool")).json()
    completed = await wait_status(client, accepted["run_id"], {"succeeded", "failed"})
    assert completed["status"] == "succeeded", completed
    async with asyncio.timeout(10):
        while True:
            connections = (
                await client.get(
                    f"/api/v1/mcp-servers/{server['id']}/connections",
                    params={"session_id": session["id"]},
                )
            ).json()["items"]
            if connections:
                job = await app.state.jobs.get(connections[0]["job_id"])
                if job.status == "waiting_approval":
                    break
            await asyncio.sleep(0.01)
    assert len(sent) == initial
    assert len(job.approval_ids) == 1
    history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()["items"]
    result = next(item for item in history if item["role"] == "tool")
    assert result["content_blocks"][0]["data"]["status"] == "error"
    assert job.id in result["content_blocks"][0]["text"]
    if not existing:
        assert (
            await decide(client, await app.state.approvals.get(job.approval_ids[0]))
        ).status_code == 200
        async with asyncio.timeout(10):
            while True:
                status = (await app.state.jobs.get(job.id)).status
                if status not in {"queued", "running", "waiting_approval"}:
                    break
                await asyncio.sleep(0.01)
        assert (await app.state.jobs.get(job.id)).status == "succeeded"
        context = await client.get(f"/api/v1/sessions/{session['id']}/context")
        cleared = await client.post(
            f"/api/v1/sessions/{session['id']}/context/clear",
            headers={"Idempotency-Key": "clear-for-retry", "If-Match": context.headers["ETag"]},
            json={"expected_context_version": context.json()["version"]},
        )
        assert cleared.status_code == 200, cleared.text
        retried = (await create_turn(client, session["id"], "retry-tool")).json()
        waiting = await wait_status(
            client, retried["run_id"], {"waiting_approval", "failed", "succeeded"}
        )
        assert waiting["status"] == "waiting_approval", waiting
        approval = await app.state.approvals.get(waiting["pending_approval_ids"][0])
        assert approval.run_id == waiting["id"] and approval.job_id is None
        await decide(client, approval)
        finished = await wait_status(client, waiting["id"], {"succeeded", "failed"})
        assert finished["status"] == "succeeded", finished


class InvalidArgumentsTransport(ModelTransport):
    async def handle_async_request(self, request):
        body = json.loads(request.content)
        self.requests.append(body)
        tool = next(
            (
                item["function"]["name"]
                for item in body.get("tools", [])
                if item["function"]["name"].startswith("mcp_tool_")
            ),
            None,
        )
        replied = any(item["role"] == "tool" for item in body["messages"])
        result = tool_stream([(tool, {"label": 123})]) if tool and not replied else chat_stream()
        return httpx2.Response(
            200, headers={"Content-Type": "text/event-stream"}, content=result.encode()
        )


@pytest.mark.parametrize(
    "connections_api",
    [{"model_transport": InvalidArgumentsTransport(), "editable": True}],
    indirect=True,
)
async def test_invalid_tool_arguments_do_not_start_a_lazy_connection_job(mcp_agent):
    fixture, _ = mcp_agent
    _, client, server, _, sent, _ = fixture
    session = (
        await seed_session(
            client,
            headers={"Idempotency-Key": "invalid-session"},
            json={"workspace_id": None, "execution_mode": "trusted_local"},
        )
    ).json()
    initial = len(sent)
    accepted = (await create_turn(client, session["id"], "invalid-tool")).json()
    assert (await wait_status(client, accepted["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"
    connections = await client.get(
        f"/api/v1/mcp-servers/{server['id']}/connections", params={"session_id": session["id"]}
    )
    assert connections.json()["items"] == []
    assert len(sent) == initial
    history = (await client.get(f"/api/v1/sessions/{session['id']}/messages")).json()["items"]
    result = next(item for item in history if item["role"] == "tool")
    assert "frozen schema" in result["content_blocks"][0]["text"]


class ChangedSourceTransport(ModelTransport):
    change = None

    async def handle_async_request(self, request):
        if self.change is not None:
            callback, self.change = self.change, None
            await callback()
        return await super().handle_async_request(request)


@pytest.mark.parametrize(
    "connections_api", [{"model_transport": ChangedSourceTransport()}], indirect=True
)
@pytest.mark.parametrize("during_accept", [False, True])
async def test_lazy_connection_does_not_follow_a_changed_frozen_server_target(
    mcp_agent, monkeypatch, during_accept
):
    fixture, _ = mcp_agent
    app, client, server, _, _, _ = fixture

    async def change():
        current = (await client.get(f"/api/v1/mcp-servers/{server['id']}")).json()
        connection = {**current["connection"], "url": "http://changed.example/mcp"}
        response = await client.patch(
            f"/api/v1/mcp-servers/{server['id']}",
            headers={"If-Match": f'"{current["version"]}"'},
            json={"connection": connection},
        )
        assert response.status_code == 200, response.text

    if during_accept:
        create = app.state.mcp_connections.create

        async def changed_create(*args, **kwargs):
            await change()
            return await create(*args, **kwargs)

        monkeypatch.setattr(app.state.mcp_connections, "create", changed_create)
    else:
        app.state.mcp_test_transport.change = change
    session = (
        await seed_session(
            client,
            headers={"Idempotency-Key": "changed-session"},
            json={"workspace_id": None, "execution_mode": "trusted_local"},
        )
    ).json()
    accepted = (await create_turn(client, session["id"], "changed-source")).json()
    assert (await wait_status(client, accepted["run_id"], {"succeeded", "failed"}))[
        "status"
    ] == "succeeded"
    connections = await client.get(
        f"/api/v1/mcp-servers/{server['id']}/connections", params={"session_id": session["id"]}
    )
    assert connections.json()["items"] == []
