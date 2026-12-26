"""An idle catalog stream belongs to the connection approved for this session."""

import json
import os
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Queue
from threading import Event, Thread

import pytest

from tests.compatibility.native_service import (
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_mcp_lazy import connections
from tests.compatibility.test_native_mcp_questions import Bridge
from tests.compatibility.test_native_mcp_questions import pytestmark as pytestmark
from tests.compatibility.test_native_runtime import FINAL, route, run_path

META = "io.modelcontextprotocol/subscriptionId"


@contextmanager
def subscribed(tmp_path, protocol, *, honor=True):
    b = Bridge()
    b.modern = protocol == "modern"
    b.expanded = False
    b.subscriptions = []
    b.replies = Queue()
    b.opened = Event()
    b.methods = []
    b.cancelled_requests = []
    b.cancelled = Event()
    b.streams = 0

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def send(self, code, data=b"", headers=None):
            self.send_response(code)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Content-Type", "application/json")
            for key, value in (headers or {}).items():
                self.send_header(key, value)
            self.end_headers()
            if data:
                self.wfile.write(data)

        def listen(self, first):
            b.streams += 1
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                self.wfile.write(first)
                self.wfile.flush()
                b.opened.set()
                while (event := b.replies.get(timeout=15)) is not None:
                    self.wfile.write(b"data: " + json.dumps(event).encode() + b"\n\n")
                    self.wfile.flush()
            except (ConnectionAbortedError, ConnectionResetError, BrokenPipeError):
                pass

        def do_GET(self):
            assert self.path == "/v1"
            if protocol == "sse":
                self.listen(b"event: endpoint\ndata: /messages\n\n")
            else:
                assert protocol == "session" and self.headers["Mcp-Session-Id"] == "local-channel"
                self.listen(b": open\n\n")

        def do_POST(self):
            message = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            method = message["method"]
            b.methods.append(method)
            if method == "tools/call" and b.suspend_at:
                assert protocol == "sse" and self.path == "/messages"
                b.rounds.append(message)
                self.send(202)
                b.sent.set()
                return
            if method == "notifications/cancelled":
                assert protocol == "sse" and self.path == "/messages"
                b.cancelled_requests.append(message["params"]["requestId"])
                self.send(202)
                b.replies.put(
                    {
                        "jsonrpc": "2.0",
                        "id": message["params"]["requestId"],
                        "error": {"code": -32800, "message": "The pending call was cancelled."},
                    }
                )
                b.cancelled.set()
                return
            if method == "subscriptions/listen":
                assert protocol == "modern" and self.headers["Mcp-Method"] == method
                assert self.headers["Mcp-Protocol-Version"] == "2026-07-28"
                assert message["params"]["notifications"] == {"toolsListChanged": True}
                assert (
                    message["params"]["_meta"]["io.modelcontextprotocol/protocolVersion"]
                    == "2026-07-28"
                )
                b.subscriptions.append(message["id"])
                ack = {
                    "jsonrpc": "2.0",
                    "method": "notifications/subscriptions/acknowledged",
                    "params": {
                        "_meta": {META: message["id"]},
                        "notifications": {"toolsListChanged": honor},
                    },
                }
                self.listen(b"data: " + json.dumps(ack).encode() + b"\n\n")
                return
            reply = b.mcp("POST", "/v1", message)
            if method == "notifications/initialized":
                self.send(202)
                return
            if method == "initialize" or method == "server/discover" and b.modern:
                reply["result"]["capabilities"]["tools"] = {"listChanged": True}
            if method == "tools/list" and b.expanded:
                reply["result"]["tools"].append(
                    {"name": "new_tool", "inputSchema": {"type": "object"}}
                )
            if protocol == "sse":
                assert self.path == "/messages"
                self.send(202)
                b.replies.put(reply)
            else:
                headers = (
                    {"Mcp-Session-Id": "local-channel"}
                    if protocol == "session" and method == "initialize"
                    else {}
                )
                self.send(200, json.dumps(reply).encode(), headers)

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as peer:
        thread = Thread(target=peer.serve_forever, args=(0.04,), daemon=True)
        thread.start()
        try:
            with (
                local_model(route(b.model)) as (model, _),
                native_client(tmp_path / "profile") as client,
            ):
                b.client = client
                provider(client, model, tools=True)
                first = begin(
                    client, "Hello", permission_level="workspace_full", harness_mode="standard"
                )
                assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
                b.session = first["session"]["id"]
                server = post(
                    client,
                    "/mcp-servers",
                    {
                        "name": "dynamic",
                        "enabled": True,
                        "write_scope": {"scope": "user"},
                        "connection": {
                            "transport": "sse" if protocol == "sse" else "streamable_http",
                            "url": f"http://127.0.0.1:{peer.server_port}/v1",
                            "auth": {"type": "none"},
                        },
                    },
                )
                b.server = "/mcp-servers/" + server["id"]
                assert not b.methods and not b.opened.is_set()
                yield b
        finally:
            b.replies.put(None)
            peer.shutdown()
            thread.join(timeout=2)


def wait_for(b, predicate):
    deadline = time.monotonic() + 5
    while True:
        (item,) = connections(b)
        if predicate(item) or time.monotonic() > deadline:
            return item
        time.sleep(0.04)


@pytest.mark.parametrize("protocol", ["modern", "sse", "session"])
def test_an_idle_notification_replaces_the_catalog_on_the_approved_channel(tmp_path, protocol):
    with subscribed(tmp_path, protocol) as b:
        b.connect()
        assert b.opened.wait(timeout=1)
        (before,) = connections(b)
        b.expanded = True
        event = {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}
        if b.modern:
            (subscription,) = b.subscriptions
            event["params"] = {"_meta": {META: subscription}}
        b.replies.put(event)
        after = wait_for(b, lambda row: row["version"] > before["version"])
        assert after["version"] > before["version"] and after["status"] == "ready"
        assert after["job_id"] == before["job_id"]
        tools = resource(b.client, b.server + "/tools")["items"]
        assert {tool["name"] for tool in tools} == {"ping", "new_tool"}
        assert all(not tool["catalog_approved"] and not tool["enabled"] for tool in tools)
        assert not b.rounds and b.methods.count("tools/list") == 2


def test_a_modern_subscription_must_honor_the_approved_filter_before_discovery(tmp_path):
    with subscribed(tmp_path, "modern", honor=False) as b:
        request = post(
            b.client,
            b.server + "/connections",
            {"session_id": b.session, "execution_context": {"mode": "trusted_local"}},
        )
        path = "/jobs/" + request["job_id"]
        pending = resource(b.client, path, FINAL)
        assert pending["status"] == "waiting_approval" and not b.methods
        b.approve(pending["approval_ids"][0])
        result = resource(b.client, path, ("failed", "recovery_required", "succeeded"))
        assert result["status"] != "succeeded"
        assert b.methods == ["server/discover", "subscriptions/listen"]
        assert not resource(b.client, b.server + "/tools")["items"]


@pytest.mark.parametrize("loss", ["closed", "wrong_subscription"])
def test_a_lost_modern_subscription_never_reopens_or_publishes_an_unowned_catalog(tmp_path, loss):
    with subscribed(tmp_path, "modern") as b:
        b.connect()
        assert b.opened.wait(timeout=1)
        b.replies.put(
            None
            if loss == "closed"
            else {
                "jsonrpc": "2.0",
                "method": "notifications/tools/list_changed",
                "params": {"_meta": {META: "unrelated"}},
            }
        )
        after = wait_for(b, lambda row: row["status"] != "ready")
        assert after["status"] == "failed"
        assert b.methods == ["server/discover", "subscriptions/listen", "tools/list"]
        assert not b.rounds


def cancel_legacy_call(b):
    run = resource(b.client, b.path)
    post(
        b.client,
        b.path + "/cancel",
        {
            "expected_version": run["version"],
            "expected_generation": run["generation"],
            "reason": "Cancel a pending legacy SSE request.",
        },
        status=202,
        headers={"If-Match": f'"{run["version"]}"'},
    )
    paused = resource(b.client, b.path, ("recovery_required", "failed", "cancelled"))
    assert paused["status"] == "recovery_required"
    ops = resource(b.client, b.path + "/operations")["items"]
    assert len([op for op in ops if op["status"] == "unknown"]) == 1


def test_a_legacy_cancellation_signals_the_original_request_and_keeps_its_result_uncertain(
    tmp_path,
):
    with subscribed(tmp_path, "sse") as b:
        b.connect()
        b.suspend_at = 1
        assert b.start() is None and b.sent.wait(timeout=5)
        cancel_legacy_call(b)
        assert b.cancelled.wait(timeout=4)
        (call,) = b.rounds
        assert b.cancelled_requests == [call["id"]]
        (before,) = connections(b)
        b.expanded = True
        b.replies.put({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
        updated = wait_for(b, lambda row: row["version"] > before["version"])
        assert updated["status"] == "ready" and updated["version"] > before["version"]
        assert b.streams == 1 and b.methods.count("tools/call") == 1


def test_a_revoked_legacy_target_cannot_receive_another_control_message(tmp_path):
    with subscribed(tmp_path, "sse") as b:
        b.connect()
        b.suspend_at = 1
        assert b.start() is None and b.sent.wait(timeout=5)
        b.enable(False)
        previous = b.methods.copy()
        cancel_legacy_call(b)
        assert not b.cancelled_requests and b.methods == previous
        assert b.streams == 1 and len(b.rounds) == 1


@pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_WINDOWS") != "1", reason="Requires the Windows broker."
)
def test_a_windows_readonly_stdio_subscription_receives_an_idle_catalog_change(tmp_path):
    from tests.compatibility.test_native_mcp_container import declare, isolated, startup

    server = r"""
const fs = require("fs");
const send = value => process.stdout.write(JSON.stringify({jsonrpc:"2.0", ...value}) + "\n");
let subscription;
let expanded = false;
require("readline").createInterface({input:process.stdin}).on("line", raw => {
    const {method, id, params} = JSON.parse(raw);
    if (method === "server/discover") {
        send({id, result:{
            supportedVersions:["2026-07-28"],
            capabilities:{tools:{listChanged:true}},
            resultType:"complete"
        }});
    } else if (method === "subscriptions/listen") {
        subscription = {"io.modelcontextprotocol/subscriptionId":id};
        send({
            method:"notifications/subscriptions/acknowledged",
            params:{_meta:subscription,notifications:params.notifications}
        });
        const poll = setInterval(() => {
            if (fs.existsSync("catalog-change")) {
                clearInterval(poll);
                expanded = true;
                send({method:"notifications/tools/list_changed",params:{_meta:subscription}});
            }
        }, 40);
    } else if (method === "tools/list" && subscription) {
        const names = expanded ? ["ping", "added"] : ["ping"];
        send({id, result:{tools:names.map(name => ({name, inputSchema:{type:"object"}}))}});
    } else {
        process.exit(2);
    }
});
"""
    with isolated(tmp_path) as (client, session):
        target = declare(client, command="node", args=["-e", server])
        request, review = startup(client, target, session)
        b = Bridge()
        b.client, b.session, b.server = client, session, target.removesuffix("/connections")
        b.approve(review["id"])
        job = resource(client, "/jobs/" + request["job_id"], FINAL, seconds=20)
        assert job["status"] == "succeeded", job["diagnostics"]
        (b.tool,) = resource(client, b.server + "/tools")["items"]
        b.enable(True)
        (before,) = connections(b)
        (tmp_path / "workspace" / "catalog-change").write_text("refresh", encoding="ascii")
        after = wait_for(b, lambda row: row["version"] > before["version"])
        assert after["version"] > before["version"] and after["status"] == "ready"
        assert after["job_id"] == before["job_id"]
        tools = resource(client, b.server + "/tools")["items"]
        assert {item["name"] for item in tools} == {"ping", "added"}
        assert all(not item["catalog_approved"] and not item["enabled"] for item in tools)
