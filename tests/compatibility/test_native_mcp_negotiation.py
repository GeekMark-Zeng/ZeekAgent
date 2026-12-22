"""The legacy test SDK is a local protocol peer only. The service executable stays native."""

import os
import socket
import time
from contextlib import contextmanager
from threading import Thread
from typing import Any

import pytest

from tests.compatibility.native_service import (
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_mcp_questions import Bridge, accepted
from tests.compatibility.test_native_runtime import FINAL, route, run_path

pytestmark = pytest.mark.skipif(
    os.name != "nt" or os.environ.get("ZEEK_NATIVE_HTTP") != "1",
    reason="Build the native Windows service first.",
)


@contextmanager
def local_peer(tmp_path, monkeypatch):
    monkeypatch.setenv("FASTMCP_CHECK_FOR_UPDATES", "off")
    monkeypatch.setenv("FASTMCP_TELEMETRY_MODE", "off")
    monkeypatch.setenv("FASTMCP_LOG_ENABLED", "false")
    monkeypatch.setenv("FASTMCP_TEST_MODE", "true")
    monkeypatch.setenv("FASTMCP_HOME", str(tmp_path / "peer"))
    uvicorn = pytest.importorskip("uvicorn")
    sdk = pytest.importorskip("fastmcp")
    from mcp_types import ElicitRequest, ElicitRequestFormParams, InputRequiredResult

    server = sdk.FastMCP("Offline form test")
    activity = []

    @server.tool
    async def ping(record: str, ctx: sdk.Context) -> Any:
        """Request confirmation before recording the label."""
        activity.append((record, ctx.request_state))
        if not ctx.input_responses:
            return InputRequiredResult(
                requestState="local-guard",
                inputRequests={
                    "label": ElicitRequest(
                        params=ElicitRequestFormParams(
                            message="Choose a label.",
                            requestedSchema={
                                "type": "object",
                                "properties": {"value": {"type": "string"}},
                                "required": ["value"],
                            },
                        )
                    )
                },
            )
        answer = ctx.input_responses["label"]
        return (
            "Label recorded."
            if answer.action == "accept" and answer.content == {"value": "amber"}
            else "Declined."
        )

    app = server.http_app(path="/v1", json_response=True, stateless_http=True)
    routes = []

    async def traced(scope, receive, send):
        if scope["type"] == "http":
            headers = dict(scope["headers"])
            routes.append(
                (
                    headers.get(b"mcp-method"),
                    headers.get(b"mcp-protocol-version"),
                    headers.get(b"mcp-name"),
                )
            )
        await app(scope, receive, send)

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen()
        host = uvicorn.Server(
            uvicorn.Config(
                traced,
                loop="asyncio",
                ws="none",
                lifespan="on",
                log_level="critical",
                access_log=False,
                timeout_graceful_shutdown=2,
            )
        )
        thread = Thread(target=host.run, kwargs={"sockets": [listener]}, daemon=True)
        thread.start()
        try:
            until = time.monotonic() + 10
            while not host.started:
                assert thread.is_alive() and time.monotonic() < until
                time.sleep(0.02)
            yield f"http://127.0.0.1:{listener.getsockname()[1]}/v1", activity, routes
        finally:
            host.should_exit = True
            thread.join(timeout=5)
            assert not thread.is_alive()


def test_a_fastmcp_guard_receives_only_the_approved_answer_on_the_same_logical_call(
    tmp_path, monkeypatch
):
    b = Bridge()
    with (
        local_peer(tmp_path, monkeypatch) as (endpoint, activity, routes),
        local_model(route(b.model)) as (model, seen),
        native_client(tmp_path / "profile") as client,
    ):
        b.client = client
        provider(client, model, tools=True)
        first = begin(client, "Hello", permission_level="workspace_full", harness_mode="standard")
        assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
        b.session = first["session"]["id"]
        server = post(
            client,
            "/mcp-servers",
            {
                "name": "guard",
                "enabled": True,
                "write_scope": {"scope": "user"},
                "connection": {
                    "transport": "streamable_http",
                    "url": endpoint,
                    "auth": {"type": "none"},
                },
            },
        )
        b.server = "/mcp-servers/" + server["id"]
        assert not routes
        b.connect()
        assert activity == []
        run = b.start()
        assert run["status"] == "waiting_input", (run.get("reason"), activity)
        question = b.pending(run)
        assert "Choose a label." in question["prompt"] and "local-guard" not in str(question)
        assert activity == [("sample", None)]
        assert b.answer(run, question, accepted()).status_code == 202
        assert (
            resource(client, b.path, ("succeeded", "failed", "recovery_required"))["status"]
            == "succeeded"
        )
        assert activity == [("sample", None), ("sample", "local-guard")]
        assert "Label recorded." in str(b.messages[-1])
        assert "amber" not in str(seen) and "local-guard" not in str(seen)
        (connection,) = resource(client, b.server + "/connections")["items"]
        assert connection["protocol_version"] == "2026-07-28"
        assert routes[0] == (b"server/discover", b"2026-07-28", None)
        assert all(version == b"2026-07-28" for _, version, _ in routes)
        assert [name for method, _, name in routes if method == b"tools/call"] == [b"ping", b"ping"]
