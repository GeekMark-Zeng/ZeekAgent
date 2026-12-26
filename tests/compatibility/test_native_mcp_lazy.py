"""Discovery may expose approved metadata, never an existing session's transport."""

import json

import pytest

from tests.compatibility.native_service import API, begin, post, resource
from tests.compatibility.test_native_mcp_questions import can_see_tool, sample
from tests.compatibility.test_native_mcp_questions import pytestmark as pytestmark
from tests.compatibility.test_native_runtime import FINAL, run_path


def new_session(b, project=None, permission="workspace_full"):
    action = begin(
        b.client, "Use ping.", project, permission_level=permission, harness_mode="standard"
    )
    b.session = action["session"]["id"]
    assert resource(b.client, run_path(action), FINAL)["status"] == "succeeded"


def turn(b):
    action = post(
        b.client,
        "/sessions/" + b.session + "/turns",
        {
            "input": {"content_blocks": [{"type": "text", "text": "Use ping."}]},
            "development_action": "new",
        },
        status=202,
    )
    return resource(b.client, "/runs/" + action["run_id"], FINAL)


def clear(b):
    context = "/sessions/" + b.session + "/context"
    current = resource(b.client, context)
    post(
        b.client,
        context + "/clear",
        {"expected_context_version": current["version"]},
        headers={"If-Match": f'"{current["version"]}"'},
        status=200,
    )


def outcome(b):
    messages = resource(b.client, "/sessions/" + b.session + "/messages")["items"]
    (result,) = [
        block
        for item in messages
        if item["role"] == "tool"
        for block in item["content_blocks"]
        if block["tool_name"] == b.tool["id"]
    ]
    assert result["data"]["status"] == "error"
    return result["text"]


def connections(b):
    return resource(b.client, b.server + "/connections?session_id=" + b.session)["items"]


def test_disconnected_workspace_tool_requests_startup_then_a_separate_call_review(tmp_path):
    with sample(tmp_path, workspace_server=True) as b:
        (old,) = connections(b)
        closed = b.client.delete(
            API + b.server + "/connections",
            params={"session_id": b.session},
            headers={"If-Match": f'"{old["version"]}"'},
        )
        assert closed.status_code == 204
        before = b.wire.copy()
        assert turn(b)["status"] == "succeeded"
        assert can_see_tool(b, b.tool["id"])
        (pending,) = connections(b)
        assert pending["job_id"] != old["job_id"]
        job_path = "/jobs/" + pending["job_id"]
        job = resource(b.client, job_path, FINAL)
        assert job["status"] == "waiting_approval"
        assert job["id"] in outcome(b) and job["id"] in str(b.messages[-1])
        assert b.wire == before
        (review,) = job["approval_ids"]
        startup = b.approve(review)
        assert startup.get("run_id") is None and startup["job_id"] == job["id"]
        assert resource(b.client, job_path, ("succeeded", "failed"))["status"] == "succeeded"
        assert not b.rounds
        clear(b)
        b.next = {"content": [{"type": "text", "text": "Acknowledged."}]}
        run = turn(b)
        assert run["status"] == "waiting_approval" and not b.rounds
        (review,) = run["pending_approval_ids"]
        call = b.approve(review)
        assert call.get("job_id") is None and call["run_id"] == run["id"]
        assert call["target"]["connection_job_id"] == job["id"]
        done = resource(
            b.client, "/runs/" + run["id"], ("succeeded", "failed", "recovery_required")
        )
        assert done["status"] == "succeeded" and len(b.rounds) == 1


def test_pending_connection_is_reused_only_for_its_own_session(tmp_path):
    with sample(tmp_path, unbound=True) as b:
        before = b.wire.copy()
        new_session(b)
        (first,) = connections(b)
        assert first["job_id"] in outcome(b)
        waiting = resource(b.client, "/jobs/" + first["job_id"], FINAL)
        assert waiting["status"] == "waiting_approval"
        clear(b)
        assert turn(b)["status"] == "succeeded"
        assert connections(b) == [first] and first["job_id"] in str(b.messages[-1])
        assert resource(b.client, "/jobs/" + first["job_id"]) == waiting
        assert b.wire == before


def test_invalid_arguments_are_rejected_before_a_connection_job_is_created(tmp_path):
    with sample(tmp_path, unbound=True) as b:
        before = b.wire.copy()
        b.arguments = {"record": 123}
        new_session(b)
        assert "frozen schema" in outcome(b)
        assert connections(b) == [] and b.wire == before


@pytest.mark.parametrize("change", ["target", "disk", "reenable"])
def test_changed_binding_cannot_start_a_connection_after_model_selection(tmp_path, change):
    with sample(tmp_path, unbound=True) as b:
        before = b.wire.copy()

        def change_binding():
            if change == "target":
                old = resource(b.client, b.server)
                new = {**old["connection"], "url": old["connection"]["url"] + "/other"}
                b.client.patch(
                    API + b.server,
                    headers={"If-Match": f'"{old["version"]}"'},
                    json={"connection": new},
                ).raise_for_status()
            elif change == "disk":
                path = b.profile / "mcp.json"
                document = json.loads(path.read_text(encoding="utf-8"))
                document["mcpServers"]["offline"]["url"] += "/other"
                path.write_text(json.dumps(document), encoding="utf-8")
            else:
                b.enable(False)
                b.enable(True)
            b.on_use = None

        b.on_use = change_binding
        new_session(b)
        assert b.on_use is None
        reason = outcome(b)
        if change == "disk":
            assert "server changed" in reason
        assert reason and connections(b) == [] and b.wire == before


@pytest.mark.parametrize("scope", ["other_workspace", "disabled", "readonly", "shadow"])
def test_ineligible_catalog_is_not_discoverable(tmp_path, scope):
    with sample(tmp_path, workspace_server=scope == "other_workspace") as b:
        before = b.wire.copy()
        if scope == "disabled":
            b.enable(False)
        project = tmp_path / "other"
        project.mkdir()
        if scope == "shadow":
            local = project / ".zeek"
            local.mkdir()
            definition = {"url": "http://127.0.0.1:1/mcp", "enabled": False}
            (local / "mcp.json").write_text(
                json.dumps({"mcpServers": {"offline": definition}}), encoding="utf-8"
            )
        new_session(b, project, "workspace_readonly" if scope == "readonly" else "workspace_full")
        assert not can_see_tool(b, b.tool["id"]) and b.tool["qualified_name"] not in str(b.messages)
        assert len(resource(b.client, b.server + "/connections")["items"]) == 1
        assert b.wire == before


@pytest.mark.parametrize("match", [True, False])
def test_an_explicit_server_selector_only_allows_that_exact_server(tmp_path, match):
    with sample(tmp_path, unbound=True) as b:
        before = b.wire.copy()
        server_id = b.tool["server_id"]
        selected = server_id if match else server_id + "0"
        post(
            b.client,
            "/agents",
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "zeekagent",
                    "type": "main",
                    "extends": "builtin",
                    "tools": ["search_tools", f"mcp:{selected}/*"],
                },
            },
        )
        new_session(b)
        assert can_see_tool(b, b.tool["id"]) == match
        if match:
            (pending,) = connections(b)
            assert pending["job_id"] in outcome(b)
            job = resource(b.client, "/jobs/" + pending["job_id"], FINAL)
            assert job["status"] == "waiting_approval"
        else:
            assert connections(b) == []
        assert b.wire == before


def test_shared_metadata_never_replays_another_sessions_results_or_approval(tmp_path):
    with sample(tmp_path, unbound=True) as b:
        private = "previous-session-only-receipt"
        b.next = {"content": [{"type": "text", "text": private}]}
        assert b.start()["status"] == "succeeded"
        assert private in str(b.messages[-1]) and len(b.rounds) == 1
        b.messages.clear()
        before = b.wire.copy()
        new_session(b)
        assert can_see_tool(b, b.tool["id"])
        (connection,) = connections(b)
        path = "/jobs/" + connection["job_id"]
        job = resource(b.client, path, FINAL)
        assert job["status"] == "waiting_approval" and job["id"] in outcome(b)
        assert private not in str(b.messages)
        for key in ("connection_id", "connection_job_id", "session_id"):
            assert b.approval["target"][key] not in str(b.messages)
        assert b.wire == before
        b.restart()
        assert resource(b.client, path)["approval_ids"] == job["approval_ids"]
        (ticket,) = job["approval_ids"]
        review = resource(b.client, "/approvals/" + ticket)
        assert review["target"]["session_id"] == b.session
        assert review["target"]["connection_id"] == connection["id"]
        assert b.wire == before
