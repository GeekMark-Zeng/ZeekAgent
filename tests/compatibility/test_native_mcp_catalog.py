"""A catalog notification must be applied before another tool call is admitted."""

import json
import time

from tests.compatibility.native_service import API, resource
from tests.compatibility.test_native_mcp_lazy import clear, connections
from tests.compatibility.test_native_mcp_questions import Bridge, sample
from tests.compatibility.test_native_mcp_questions import pytestmark as pytestmark


def notification_stream(*messages):
    return (
        200,
        b"".join(b"data: " + json.dumps(item).encode() + b"\n\n" for item in messages),
        "text/event-stream",
    )


def notify(monkeypatch, changed, *, malformed=False):
    original = Bridge.mcp

    def server(self, method, path, message):
        result = original(self, method, path, message)
        match message["method"]:
            case "initialize":
                result["result"]["capabilities"]["tools"] = {"listChanged": True}
            case "tools/list" if self.rounds and changed:
                result["result"]["tools"].append(
                    {"name": "new_tool", "inputSchema": None if malformed else {"type": "object"}}
                )
            case "tools/call":
                return notification_stream(
                    {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"},
                    result,
                )
        return result

    monkeypatch.setattr(Bridge, "mcp", server)


def invoke(b):
    b.next = {"content": [{"type": "text", "text": "Acknowledged."}]}
    result = b.start()
    assert result["status"] == "succeeded", result.get("reason")
    assert len(b.rounds) == 1 and "Acknowledged." in str(b.messages[-1])


def test_a_catalog_change_revokes_old_approval_without_reconnecting_or_replaying(
    tmp_path, monkeypatch
):
    notify(monkeypatch, True)
    with sample(tmp_path) as b:
        (before,) = connections(b)
        invoke(b)
        deadline = time.monotonic() + 4
        while True:
            tools = resource(b.client, b.server + "/tools")["items"]
            if len(tools) == 2 or time.monotonic() > deadline:
                break
            time.sleep(0.05)
        assert {tool["name"] for tool in tools} == {"ping", "new_tool"}
        assert all(not tool["enabled"] and not tool["catalog_approved"] for tool in tools)
        old = next(tool for tool in tools if tool["name"] == "ping")
        assert old["catalog_digest"] != b.tool["catalog_digest"]
        assert old["id"] == b.tool["id"]
        assert (
            b.client.patch(
                API + "/mcp-tools/" + old["id"],
                headers={"If-Match": f'"{old["version"]}"'},
                json={"enabled": True, "catalog_digest": b.tool["catalog_digest"]},
            ).status_code
            == 409
        )
        (current,) = connections(b)
        assert current["version"] > before["version"]
        assert current["status"] == "ready" and current["job_id"] == before["job_id"]
        assert sum(item[2]["method"] == "initialize" for item in b.wire) == 1
        assert len(b.rounds) == 1


def test_an_unchanged_notification_allows_the_next_separately_reviewed_call(tmp_path, monkeypatch):
    notify(monkeypatch, False)
    with sample(tmp_path) as b:
        (before,) = connections(b)
        invoke(b)
        clear(b)
        b.rounds.clear()
        previous = b.approval["operation_id"]
        invoke(b)
        assert b.approval["operation_id"] != previous
        (current,) = connections(b)
        assert current["version"] == before["version"]
        (tool,) = resource(b.client, b.server + "/tools")["items"]
        assert tool["version"] == b.tool["version"] and tool["catalog_approved"]


def test_invalid_refresh_closes_the_channel_without_replaying_the_confirmed_call(
    tmp_path, monkeypatch
):
    notify(monkeypatch, True, malformed=True)
    with sample(tmp_path) as b:
        invoke(b)
        deadline = time.monotonic() + 4
        while True:
            (current,) = connections(b)
            if current["status"] != "ready" or time.monotonic() > deadline:
                break
            time.sleep(0.05)
        assert current["status"] == "failed"
        assert current["last_error"]["code"] == "dependency_unavailable"
        receipt = resource(b.client, "/operations/" + b.approval["operation_id"])
        assert receipt["status"] == "succeeded" and len(b.rounds) == 1
