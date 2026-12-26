"""Offline MCP rounds across actual app HTTP, approval, input and tool boundaries."""

import json
import os
import secrets
from contextlib import ExitStack, contextmanager
from threading import Event

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import (
    API,
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_event_delivery import receive
from tests.compatibility.test_native_files import _scope_request
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path
from tests.compatibility.test_native_standalone import standalone

pytestmark = pytest.mark.skipif(
    os.name != "nt" or os.environ.get("ZEEK_NATIVE_HTTP") != "1",
    reason="Build the Windows service first.",
)

SECRET_STATE = "local-continuation-for-remote-only"


def elicitation():
    return {
        "resultType": "input_required",
        "requestState": SECRET_STATE,
        "inputRequests": {
            "label": {
                "method": "elicitation/create",
                "params": {
                    "mode": "form",
                    "message": "Choose a label.",
                    "requestedSchema": {
                        "type": "object",
                        "properties": {"value": {"type": "string", "minLength": 1}},
                        "required": ["value"],
                        "additionalProperties": False,
                    },
                },
            }
        },
    }


def accepted(action="accept"):
    value = {"action": action}
    if action == "accept":
        value["content"] = {"value": "amber"}
    return {"responses": {"label": value}}


class Bridge:
    def __init__(self):
        self.rounds = []
        self.messages = []
        self.tool = None
        self.arguments = {"record": "sample"}
        self.on_use = None
        self.next = elicitation()
        self.suspend_at = None
        self.modern = False
        self.sent = Event()
        self.release = Event()

    def restart(self):
        self.host.close()
        self.client = self.host.enter_context(native_client(self.profile))

    def model(self, body):
        if scope := _scope_request(body):
            return scope
        self.messages.append(body)
        if not self.tool:
            return response("Ready.")
        if any(m.get("tool_call_id") == "ping" for m in body["messages"]):
            return response("Completed.")
        if self.tool["id"] not in {item["function"]["name"] for item in body.get("tools", ())}:
            if any(m.get("tool_call_id") == "discover" for m in body["messages"]):
                return response("Unavailable in this session.")
            return response(tool="search_tools", name="discover", query=self.tool["id"], load=True)
        if self.on_use:
            self.on_use()
        return response(tool=self.tool["id"], name="ping", **self.arguments)

    def mcp(self, method, path, message):
        assert method == "POST" and path == "/v1"
        match message["method"]:
            case "server/discover":
                if self.modern:
                    return {
                        "jsonrpc": "2.0",
                        "id": message["id"],
                        "result": {
                            "supportedVersions": ["2026-07-28"],
                            "capabilities": {"tools": {}},
                            "resultType": "complete",
                        },
                    }
                return {
                    "jsonrpc": "2.0",
                    "id": message["id"],
                    "error": {"code": -32601, "message": "Method not found"},
                }
            case "initialize":
                out = {
                    "capabilities": {"tools": {}},
                    "protocolVersion": "2025-06-18",
                    "serverInfo": {"name": "offline", "version": "1"},
                }
            case "notifications/initialized":
                return 202, b"", "application/json"
            case "tools/list":
                out = {
                    "tools": [
                        {
                            "name": "ping",
                            "description": "Confirm a label",
                            "inputSchema": {
                                "type": "object",
                                "required": ["record"],
                                "properties": {"record": {"type": "string"}},
                            },
                        }
                    ]
                }
            case "tools/call":
                self.rounds.append(message["params"])
                if self.suspend_at == len(self.rounds):
                    self.sent.set()
                    self.release.wait(timeout=12)
                    return None
                out = self.next
                self.next = {"content": [{"type": "text", "text": "Label recorded."}]}
                if out is None:
                    return None
            case _:
                raise AssertionError(message["method"])
        return {"jsonrpc": "2.0", "id": message["id"], "result": out}

    def approve(self, approval_id):
        path = "/approvals/" + approval_id
        ticket = resource(self.client, path)
        assert ticket["allowed_grant_scopes"] == ["none"]
        post(
            self.client,
            path + "/decisions",
            {
                "decision": "approve",
                "grant_scope": "none",
                "expected_version": ticket["request_version"],
                "action_digest": ticket["action_digest"],
            },
            status=200,
            headers={"If-Match": f'"{ticket["version"]}"'},
        )
        return ticket

    def connect(self):
        queued = post(
            self.client,
            self.server + "/connections",
            {"session_id": self.session, "execution_context": {"mode": "trusted_local"}},
        )
        jobpath = "/jobs/" + queued["job_id"]
        job = resource(self.client, jobpath, FINAL)
        assert job["status"] == "waiting_approval", job.get("error")
        self.approve(job["approval_ids"][0])
        done = resource(self.client, jobpath, ("succeeded", "failed", "recovery_required"))
        assert done["status"] == "succeeded", done.get("error")
        (tool,) = resource(self.client, self.server + "/tools")["items"]
        self.tool = tool
        if not tool.get("enabled"):
            self.enable(True)

    def enable(self, enabled):
        tool = self.tool
        self.tool = (
            self.client.patch(
                API + "/mcp-tools/" + tool["id"],
                headers={"If-Match": f'"{tool["version"]}"'},
                json={"enabled": enabled, "catalog_digest": tool["catalog_digest"]},
            )
            .raise_for_status()
            .json()
        )

    def start(self):
        second = post(
            self.client,
            "/sessions/" + self.session + "/turns",
            {
                "input": {
                    "content_blocks": [{"type": "text", "text": "Use the approved ping operation."}]
                },
                "development_action": "new",
            },
            status=202,
        )
        self.path = "/runs/" + second["run_id"]
        waiting = resource(self.client, self.path, FINAL)
        assert waiting["status"] == "waiting_approval", (waiting.get("reason"), len(self.messages))
        assert not self.rounds
        self.approval = self.approve(waiting["pending_approval_ids"][0])
        if self.suspend_at == 1:
            return None
        return resource(
            self.client, self.path, ("succeeded", "failed", "waiting_input", "recovery_required")
        )

    def pending(self, run):
        assert run["status"] == "waiting_input", (
            run["status"],
            run.get("reason"),
            len(self.rounds),
        )
        questions = resource(self.client, self.path + "/questions")["items"]
        (question,) = [item for item in questions if item["status"] == "pending"]
        assert question["reason"] == "mcp_elicitation"
        assert SECRET_STATE not in str(question)
        return question

    def answer(self, run, prompt, body):
        return self.client.post(
            API + self.path + "/inputs",
            headers={"Idempotency-Key": secrets.token_hex(16), "If-Match": f'"{run["version"]}"'},
            json={
                "kind": "answer",
                "question_id": prompt["id"],
                "expected_generation": run["generation"],
                "input": {
                    "content_blocks": [
                        {
                            "type": "text",
                            "text": body if isinstance(body, str) else json.dumps(body),
                        }
                    ]
                },
            },
        )


@contextmanager
def sample(
    tmp_path, suspend_at=None, *, unbound=False, permission="workspace_full", workspace_server=False
):
    bridge = Bridge()
    bridge.suspend_at = suspend_at
    root = None if unbound else tmp_path / "workspace"
    if root:
        root.mkdir()
    with (
        local_model(route(bridge.model)) as (model, bridge.seen),
        local_model(bridge.mcp) as (mcp, bridge.wire),
        ExitStack() as host,
    ):
        bridge.host = host
        bridge.profile = tmp_path / "profile"
        entry = (
            standalone(tmp_path, "--data-dir", str(bridge.profile))
            if suspend_at
            else native_client(bridge.profile)
        )
        client = bridge.client = host.enter_context(entry)
        provider(client, model, tools=True)
        first = begin(client, "Hello", root, permission_level=permission, harness_mode="standard")
        assert resource(client, run_path(first), FINAL)["status"] == "succeeded"
        bridge.session = first["session"]["id"]
        server = post(
            client,
            "/mcp-servers",
            {
                "name": "offline",
                "enabled": True,
                "write_scope": (
                    {"scope": "workspace", "workspace_id": first["session"]["workspace_id"]}
                    if workspace_server
                    else {"scope": "user"}
                ),
                "connection": {
                    "transport": "streamable_http",
                    "url": mcp,
                    "auth": {"type": "none"},
                },
            },
        )
        bridge.server = "/mcp-servers/" + server["id"]
        bridge.connect()
        try:
            yield bridge
        finally:
            bridge.release.set()


@pytest.mark.parametrize("decision", ["accept", "decline", "cancel"])
def test_one_authorized_call_can_request_an_explicit_answer_without_repeating_the_first_round(
    tmp_path, decision
):
    with sample(tmp_path) as b:
        run = b.start()
        question = b.pending(run)
        assert "Choose a label." in question["prompt"]
        assert len(b.rounds) == 1
        form = accepted(decision)
        assert b.answer(run, question, form).status_code == 202
        done = resource(
            b.client, b.path, ("succeeded", "failed", "recovery_required", "waiting_approval")
        )
        assert done["status"] == "succeeded", done.get("reason")
        initial = {"name": "ping", "arguments": {"record": "sample"}}
        assert b.rounds == [
            initial,
            {**initial, "inputResponses": form["responses"], "requestState": SECRET_STATE},
        ]
        assert "Label recorded." in str(b.messages[-1])
        assert SECRET_STATE not in str(b.seen) and "amber" not in str(b.seen)
        result = resource(b.client, "/operations/" + b.approval["operation_id"])
        assert result["status"] == "succeeded" and result["result"]["artifact_id"]


def test_wrong_or_duplicate_answer_cannot_spend_a_question_or_send_another_round(tmp_path):
    with sample(tmp_path) as b:
        run = b.start()
        question = b.pending(run)
        for body in [
            {"responses": {"label": {"action": "accept", "content": {"wrong": "value"}}}},
            {"responses": {"label": {"action": "decline", "content": {}}}},
            '{"responses":{"label":{"action":"cancel","action":"accept"}}}',
        ]:
            assert b.answer(run, question, body).status_code == 422
            assert len(b.rounds) == 1
            assert b.pending(run) == question
        assert b.answer(run, question, accepted("decline")).status_code == 202
        assert (
            resource(b.client, b.path, ("succeeded", "failed", "recovery_required"))["status"]
            == "succeeded"
        )
        assert b.answer(run, question, accepted("cancel")).status_code in {409, 412}
        assert len(b.rounds) == 2


def test_a_disabled_tool_cannot_receive_a_pending_answer(tmp_path):
    with sample(tmp_path) as b:
        run = b.start()
        question = b.pending(run)
        b.enable(False)
        assert b.answer(run, question, accepted()).status_code in {403, 409, 412}
        assert len(b.rounds) == 1


@pytest.mark.parametrize("decision", ["approve", "reject"])
def test_restart_requires_an_explicit_reconnect_before_a_question_can_continue(tmp_path, decision):
    with sample(tmp_path) as b:
        pending = b.pending(b.start())
        previous = list(b.wire)
        b.restart()
        interrupted = resource(b.client, b.path)
        assert b.pending(interrupted) == pending
        assert b.answer(interrupted, pending, accepted()).status_code in {403, 409, 412}
        assert b.wire == previous
        b.connect()
        assert len(b.rounds) == 1
        active = resource(b.client, b.path)
        assert b.pending(active) == pending
        result = b.answer(active, pending, accepted())
        assert result.status_code == 202, result.json()
        waiting = resource(
            b.client, b.path, ("succeeded", "failed", "recovery_required", "waiting_approval")
        )
        assert waiting["status"] == "waiting_approval" and len(b.rounds) == 1
        (ticket_id,) = waiting["pending_approval_ids"]
        ticket = resource(b.client, "/approvals/" + ticket_id)
        assert ticket["operation_id"] != b.approval["operation_id"]
        assert ticket["target"]["connection_job_id"] != b.approval["target"]["connection_job_id"]
        assert ticket["target"]["connection_id"] == b.approval["target"]["connection_id"]
        assert SECRET_STATE not in str(ticket) and "amber" not in str(ticket)
        if decision == "reject":
            post(
                b.client,
                "/approvals/" + ticket_id + "/decisions",
                {
                    "decision": "reject",
                    "grant_scope": "none",
                    "expected_version": ticket["version"],
                    "action_digest": ticket["action_digest"],
                },
                status=200,
                headers={"If-Match": f'"{ticket["version"]}"'},
            )
            resource(b.client, b.path, ("succeeded", "failed", "recovery_required"))
            assert len(b.rounds) == 1
            return
        b.approve(ticket_id)
        done = resource(b.client, b.path, ("succeeded", "failed", "recovery_required"))
        assert done["status"] == "succeeded", done.get("reason")
        assert len(b.rounds) == 2 and b.rounds[-1]["requestState"] == SECRET_STATE
        assert SECRET_STATE not in str(b.seen) and "amber" not in str(b.seen)


def test_a_reenabled_tool_is_a_new_binding_for_pending_replies(tmp_path):
    with sample(tmp_path) as b:
        run = b.start()
        question = b.pending(run)
        b.enable(False)
        b.enable(True)
        assert b.answer(run, question, accepted()).status_code in {403, 409, 412}
        assert len(b.rounds) == 1


def test_each_new_question_uses_only_its_corresponding_answer_and_state(tmp_path):
    with sample(tmp_path) as b:
        run = b.start()
        question = b.pending(run)
        b.next = elicitation()
        b.next["requestState"] = "second-state"
        b.next["inputRequests"]["label"]["params"]["message"] = "Choose another label."
        assert b.answer(run, question, accepted()).status_code == 202
        import time

        deadline = time.monotonic() + 6
        while True:
            waiting = resource(b.client, b.path)
            if (
                waiting["version"] > run["version"]
                and waiting["status"] == "waiting_input"
                and len(b.rounds) == 2
            ):
                break
            assert time.monotonic() < deadline, waiting["status"]
            time.sleep(0.025)
        ask = b.pending(waiting)
        assert ask["id"] != question["id"] and "Choose another label" in ask["prompt"]
        assert b.answer(waiting, ask, accepted("cancel")).status_code == 202
        assert (
            resource(b.client, b.path, ("succeeded", "failed", "recovery_required"))["status"]
            == "succeeded"
        )
        assert [v.get("requestState") for v in b.rounds] == [None, SECRET_STATE, "second-state"]
        assert b.rounds[-1]["inputResponses"] == accepted("cancel")["responses"]


def resolve(b, op, data, is_input, owner=None, *, abort=False):
    evidence = (
        b.client.post(
            API + "/artifacts",
            headers={"Idempotency-Key": secrets.token_hex(16)},
            data={"purpose": "evidence", **({"session_id": owner} if owner else {})},
            files={"file": ("receipt.json", json.dumps(data).encode(), "application/json")},
        )
        .raise_for_status()
        .json()
    )
    return b.client.post(
        API + "/operations/" + op["id"] + "/resolutions",
        headers={"If-Match": f'"{op["version"]}"', "Idempotency-Key": secrets.token_hex(16)},
        json={
            "outcome": "abort" if abort else "confirmed_succeeded",
            "note": "Verified the operation against the original server record.",
            "evidence_artifact_ids": [evidence["id"]],
            "action_digest": op["action_digest"],
            "expected_version": op["version"],
            **(
                {}
                if abort
                else {"result": {"artifact_id": evidence["id"], "input_required": is_input}}
            ),
        },
    )


def resume(b):
    run = resource(b.client, b.path)
    post(
        b.client,
        b.path + "/resume",
        {
            "action": "continue",
            "expected_version": run["version"],
            "expected_generation": run["generation"],
            "checkpoint_ref": run["checkpoint_ref"],
        },
        headers={"If-Match": f'"{run["version"]}"'},
        status=202,
    )


def progress(b, end):
    with b.client.stream("GET", API + "/events?run_id=" + b.path.split("/")[-1]) as stream:
        events = receive(stream, lambda item: item["type"] == end)
    selected = [
        event
        for _, event in events
        if event["type"] == "tool.execution" and event["payload"]["tool_call_id"] == "ping"
    ]
    for event in selected:
        assert_design_schema("ToolExecutionEvent", event)
        assert event["payload"]["tool_name"] == b.tool["id"]
        assert SECRET_STATE not in str(event) and "amber" not in str(event)
    return selected


def test_a_form_receipt_never_announces_tool_success_before_the_final_answer(tmp_path):
    with sample(tmp_path) as b:
        waiting = b.start()
        assert b.answer(waiting, b.pending(waiting), accepted()).status_code == 202
        done = resource(b.client, b.path, ("succeeded", "failed", "recovery_required"))
        assert done["status"] == "succeeded"
        events = progress(b, "run.finished")
        assert [row["payload"]["status"] for row in events] == ["running", "running", "succeeded"]
        parent = b.approval["operation_id"]
        assert events[-1]["payload"]["operation_id"] == parent
        for number, event in enumerate(events[:-1]):
            request = resource(b.client, "/operations/" + event["payload"]["operation_id"])
            assert request["normalized_action"]["round"] == number
            assert request["normalized_action"]["parent_operation_id"] == parent
            assert request["invocation_id"] == event["invocation_id"]
        assert len(b.rounds) == 2


@pytest.mark.parametrize("number", [1, 2])
def test_cancelling_a_sent_round_is_reconcilable_before_restarting(tmp_path, number):
    with sample(tmp_path, number) as b:
        waiting = b.start()
        if number == 2:
            assert b.answer(waiting, b.pending(waiting), accepted()).status_code == 202
        assert b.sent.wait(timeout=8)
        run = resource(b.client, b.path)
        post(
            b.client,
            b.path + "/cancel",
            {
                "expected_version": run["version"],
                "expected_generation": run["generation"],
                "reason": "Cancel while awaiting a tool receipt.",
            },
            status=202,
            headers={"If-Match": f'"{run["version"]}"'},
        )
        b.release.set()
        paused = resource(b.client, b.path, ("recovery_required", "cancelled", "failed"))
        assert paused["status"] == "recovery_required"
        unsettled = [
            op
            for op in resource(b.client, b.path + "/operations")["items"]
            if op["status"] in ("running", "unknown")
        ]
        assert [op["status"] for op in unsettled] == ["unknown"]
        op = unsettled[0]
        assert op["normalized_action"]["round"] == number - 1
        events = progress(b, "recovery.required")
        assert [row["payload"]["status"] for row in events] == ["running"] * number + ["unknown"]
        start, end = events[-2:]
        assert start["attempt_id"] == end["attempt_id"]
        assert start["payload"]["operation_id"] == end["payload"]["operation_id"] == op["id"]
        supplied = {"content": [{"type": "text", "text": "The operator cancelled."}]}
        stale = {**op, "version": op["version"] - 1}
        other = {**op, "action_digest": b.approval["action_digest"]}
        assert resolve(b, stale, supplied, False, abort=True).status_code == 412
        assert resolve(b, other, supplied, False, abort=True).status_code == 409
        assert resolve(b, op, supplied, False).status_code == 409
        assert resource(b.client, "/operations/" + op["id"]) == op
        closed = resolve(b, op, supplied, False, abort=True)
        assert closed.status_code == 200 and closed.json()["status"] == "failed"
        assert resource(b.client, b.path)["status"] == "recovery_required"
        assert len(b.rounds) == number


@pytest.mark.parametrize("sdk", [False, True])
def test_reconciled_interruption_reuses_the_receipt_and_sends_only_the_answer(tmp_path, sdk):
    with sample(tmp_path) as b:
        b.next = None
        assert b.start()["status"] == "recovery_required"
        (op,) = [
            item
            for item in resource(b.client, b.path + "/operations")["items"]
            if item["status"] == "unknown"
        ]
        assert op["normalized_action"]["kind"] == "mcp_round"
        for invalid, flag in [
            ({"resultType": "input_required", "requestState": "state"}, True),
            (elicitation(), False),
            ({"content": []}, True),
            ({"content": []}, "false"),
        ]:
            assert resolve(b, op, invalid, flag).status_code == 422
        request = elicitation()
        if sdk:
            for a, z in [
                ("resultType", "result_type"),
                ("requestState", "request_state"),
                ("inputRequests", "input_requests"),
            ]:
                request[z] = request.pop(a)
            params = request["input_requests"]["label"]["params"]
            params["requested_schema"] = params.pop("requestedSchema")
        success = resolve(b, op, request, True)
        assert success.status_code == 200, success.json()
        resume(b)
        run = resource(
            b.client, b.path, ("waiting_input", "failed", "succeeded", "waiting_approval")
        )
        assert len(b.rounds) == 1
        assert b.answer(run, b.pending(run), accepted()).status_code == 202
        assert (
            resource(b.client, b.path, ("succeeded", "failed", "recovery_required"))["status"]
            == "succeeded"
        )
        assert len(b.rounds) == 2 and b.rounds[-1]["requestState"] == SECRET_STATE


def test_a_manually_reconciled_terminal_receipt_never_reissues_the_tool(tmp_path):
    with sample(tmp_path) as b:
        b.next = None
        assert b.start()["status"] == "recovery_required"
        (op,) = [
            op
            for op in resource(b.client, b.path + "/operations")["items"]
            if op["status"] == "unknown"
        ]
        assert (
            resolve(
                b, op, {"content": [{"type": "text", "text": "Confirmed receipt."}]}, False
            ).status_code
            == 200
        )
        resume(b)
        assert (
            resource(b.client, b.path, ("succeeded", "failed", "waiting_approval"))["status"]
            == "succeeded"
        )
        assert len(b.rounds) == 1 and "Confirmed receipt." in str(b.messages[-1])


@pytest.mark.parametrize("number", [1, 2])
def test_a_process_interruption_stays_unknown_until_the_real_round_is_reconciled(tmp_path, number):
    with sample(tmp_path, number) as b:
        run = b.start()
        if number == 2:
            assert b.answer(run, b.pending(run), accepted()).status_code == 202
        assert b.sent.wait(timeout=8)
        # The fixture owns this exact server process. Closing the standalone
        # context terminates it while the peer still holds the tools/call.
        previous = list(b.wire)
        b.restart()
        b.release.set()
        paused = resource(b.client, b.path)
        assert paused["status"] == "recovery_required" and previous == b.wire
        (op,) = [
            op
            for op in resource(b.client, b.path + "/operations")["items"]
            if op["status"] == "unknown"
        ]
        assert op["normalized_action"]["round"] == number - 1
        events = progress(b, "recovery.required")
        assert [row["payload"]["status"] for row in events] == ["running"] * number + ["unknown"]
        assert events[-1]["payload"]["operation_id"] == op["id"]
        supplied = {"content": [{"type": "text", "text": "Completed by the remote service."}]}
        resolution = resolve(b, op, supplied, False)
        assert resolution.status_code == 200, resolution.json()
        assert previous == b.wire and resource(b.client, b.path)["status"] == "recovery_required"
        b.connect()
        resume(b)
        assert (
            resource(b.client, b.path, ("succeeded", "failed", "waiting_approval"))["status"]
            == "succeeded"
        )
        assert len(b.rounds) == number and "Completed by the remote service." in str(b.messages[-1])


def can_see_tool(peer, name):
    return any(
        tool["function"]["name"] == name for body in peer.messages for tool in body.get("tools", [])
    )


def test_unbound_user_http_tool_still_needs_both_reviews_and_exposes_no_workspace(tmp_path):
    with sample(tmp_path, unbound=True) as b:
        run = b.start()
        question = b.pending(run)
        assert b.approval["target"]["workspace_id"] is None
        assert b.approval["target"]["session_id"] == b.session
        assert b.answer(run, question, accepted()).status_code == 202
        assert (
            resource(b.client, b.path, ("succeeded", "failed", "recovery_required"))["status"]
            == "succeeded"
        )
        assert len(b.rounds) == 2
        assert can_see_tool(b, b.tool["id"])
        for name in [
            "read_file",
            "write_file",
            "run_shell",
            "run_browser",
            "list_directory",
            "run_validation",
        ]:
            assert not can_see_tool(b, name)


@pytest.mark.parametrize("same_session", [False, True])
def test_unbound_remote_tool_cannot_escape_the_approved_session_or_readonly_limit(
    tmp_path, same_session
):
    with sample(
        tmp_path,
        unbound=True,
        permission="workspace_readonly" if same_session else "workspace_full",
    ) as b:
        before = b.wire.copy()
        (original,) = resource(b.client, b.server + "/connections")["items"]
        if same_session:
            action = post(
                b.client,
                "/sessions/" + b.session + "/turns",
                {
                    "input": {"content_blocks": [{"type": "text", "text": "Use the ping tool."}]},
                    "development_action": "new",
                },
                status=202,
            )
        else:
            action = begin(
                b.client,
                "Use the ping tool.",
                permission_level="workspace_full",
                harness_mode="standard",
            )
        path = "/runs/" + action["run_id"] if same_session else run_path(action)
        assert resource(b.client, path, FINAL)["status"] == "succeeded"
        assert b.rounds == [] and b.wire == before
        connections = resource(b.client, b.server + "/connections")["items"]
        assert original in connections
        if same_session:
            assert connections == [original] and not can_see_tool(b, b.tool["id"])
        else:
            assert can_see_tool(b, b.tool["id"])
            session = action["session"]["id"]
            (pending,) = [c for c in connections if c["session_id"] == session]
            assert pending["id"] != original["id"] and pending["job_id"] != original["job_id"]
            job = resource(b.client, "/jobs/" + pending["job_id"], FINAL)
            assert job["status"] == "waiting_approval"
            (review,) = job["approval_ids"]
            assert resource(b.client, "/approvals/" + review)["job_id"] == pending["job_id"]
            assert b.wire == before


def test_unbound_mode_never_launches_a_local_mcp_process(tmp_path):
    with sample(tmp_path, unbound=True) as b:
        server = post(
            b.client,
            "/mcp-servers",
            {
                "name": "local",
                "write_scope": {"scope": "user"},
                "enabled": True,
                "connection": {
                    "transport": "stdio",
                    "command": "node",
                    "execution_mode": "trusted_local",
                    "args": ["--version"],
                },
            },
        )
        result = b.client.post(
            API + "/mcp-servers/" + server["id"] + "/connections",
            headers={"Idempotency-Key": secrets.token_hex(16)},
            json={"session_id": b.session, "execution_context": {"mode": "trusted_local"}},
        )
        assert result.status_code == 403
        assert resource(b.client, "/mcp-servers/" + server["id"] + "/connections")["items"] == []


def test_an_answer_cannot_cross_to_an_incompatible_protocol_after_reconnect(tmp_path):
    with sample(tmp_path) as b:
        question = b.pending(b.start())
        b.restart()
        b.modern = True
        b.connect()
        waiting = resource(b.client, b.path)
        assert b.answer(waiting, question, accepted()).status_code in {403, 409, 412}
        assert len(b.rounds) == 1
