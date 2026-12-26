"""A reviewed edit never executes either proposal without another decision."""

import json
import os

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import API, post, resource
from tests.compatibility.test_native_coordination import wait_for
from tests.compatibility.test_native_mcp_questions import resolve, resume, sample
from tests.compatibility.test_native_runtime import FINAL

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1", reason="Needs the native server."
)


def review(b, text="Use the approved ping operation."):
    first = post(
        b.client,
        "/sessions/" + b.session + "/turns",
        {
            "input": {"content_blocks": [{"type": "text", "text": text}]},
            "development_action": "new",
        },
        status=202,
    )
    b.path = "/runs/" + first["run_id"]
    return pending(b, 1)


FINISHED = tuple(status for status in FINAL if status != "waiting_approval")


def pending(b, number):
    run = wait_for(
        b.client,
        b.path,
        lambda item: item["status"] in FINISHED or bool(item.get("pending_approval_ids")),
    )
    assert run["status"] == "waiting_approval", run.get("reason")
    (identifier,) = run["pending_approval_ids"]
    item = resource(b.client, "/approvals/" + identifier)
    assert_design_schema("Approval", item)
    assert item["status"] == "pending" and item["request_version"] == number
    assert item["high_risk"] is True and item["allowed_grant_scopes"] == ["none"]
    assert not b.rounds
    return item


def decide(b, ticket, choice, key, *, status=200, **options):
    reply = b.client.post(
        API + "/approvals/" + ticket["id"] + "/decisions",
        headers={"If-Match": f'"{ticket["version"]}"', "Idempotency-Key": key},
        json={
            "expected_version": ticket["request_version"],
            "action_digest": ticket["action_digest"],
            "decision": choice,
            "grant_scope": "none",
            **options,
        },
    )
    assert reply.status_code == status, reply.text
    return reply.json()


def test_each_edited_mcp_proposal_requires_its_own_receipt_and_one_time_consent(tmp_path):
    with sample(tmp_path) as b:
        b.next = {"content": [{"type": "text", "text": "Confirmed."}]}
        initial = review(b)
        assert "edit" in initial["allowed_decisions"]
        assert initial["editable_args"] == {"record": "sample"}
        assert initial["editable_tool_name"] == b.tool["id"]
        assert initial["argument_schema"]["properties"]["record"]["type"] == "string"
        before = len(b.messages)
        next_args = {"record": "revised"}
        first = decide(b, initial, "edit", "edit-1", edited_args=next_args)
        assert first["approval"]["status"] == "superseded" and first["grant_id"] is None
        current = pending(b, 2)
        assert current["edited_from_approval_id"] == initial["id"]
        assert current["operation_id"] != initial["operation_id"]
        assert current["action_digest"] != initial["action_digest"]
        assert current["editable_args"] == next_args
        assert decide(b, initial, "edit", "edit-1", edited_args=next_args) == first
        decide(b, initial, "approve", "old", status=412)
        args = {"record": "published"}
        decide(b, current, "edit", "edit-2", edited_args=args)
        last = pending(b, 3)
        assert last["edited_from_approval_id"] == current["id"]
        assert last["editable_args"] == args
        assert len(b.messages) == before
        decide(b, last, "approve", "permit")
        done = resource(b.client, b.path, FINISHED)
        assert done["status"] == "succeeded", done.get("reason")
        assert len(b.messages) == before + 1
        assert [item["arguments"] for item in b.rounds] == [args]
        receipt = next(m for m in b.messages[-1]["messages"] if m.get("tool_call_id") == "ping")
        assert json.loads(receipt["content"])["reviewed_arguments"] == args
        assert decide(b, last, "approve", "permit")["approval"]["status"] == "approved"
        assert len(b.rounds) == 1


def test_rejected_edits_leave_the_initial_mcp_call_pending_and_unspent(tmp_path):
    with sample(tmp_path) as b:
        original = review(b)
        for i, arguments in enumerate(({}, {"record": True}, {"record": "sample"})):
            decide(b, original, "edit", f"bad-{i}", edited_args=arguments, status=422)
        decide(
            b,
            original,
            "edit",
            "scope",
            edited_args={"record": "ok"},
            grant_scope="session",
            status=422,
        )
        assert pending(b, 1) == original
        decide(b, original, "reject", "deny")
        assert resource(b.client, b.path, FINISHED)["status"] == "succeeded"
        assert not b.rounds


def test_edit_is_not_consent_after_the_original_tool_is_disabled(tmp_path):
    with sample(tmp_path) as b:
        original = review(b)
        decide(b, original, "edit", "change", edited_args={"record": "revised"})
        second = pending(b, 2)
        b.enable(False)
        decide(b, second, "approve", "reviewed")
        terminal = resource(b.client, b.path, FINISHED)
        assert terminal["status"] in {"failed", "succeeded"}
        assert not b.rounds


def test_an_approved_edit_does_not_count_as_a_formal_verification(tmp_path):
    with sample(tmp_path) as b:
        b.next = {"content": [{"type": "text", "text": "Confirmed."}]}
        original = review(b, "Call the local test operation.")
        args = {"record": "edited"}
        decide(b, original, "edit", "edit", edited_args=args)
        decide(b, pending(b, 2), "approve", "allow")
        finished = resource(b.client, b.path, FINISHED)
        assert [call["arguments"] for call in b.rounds] == [args]
        assert finished["status"] == "failed" and "Verification" in finished["reason"]


def test_interrupted_edited_mcp_round_keeps_the_only_valid_receipt(tmp_path):
    with sample(tmp_path, suspend_at=1) as b:
        original = review(b)
        args = {"record": "revised"}
        decide(b, original, "edit", "new-args", edited_args=args)
        amended = pending(b, 2)
        decide(b, amended, "approve", "confirm")
        assert b.sent.wait(8)
        b.restart()
        b.release.set()
        assert resource(b.client, b.path)["status"] == "recovery_required"
        (unknown,) = [
            op
            for op in resource(b.client, b.path + "/operations")["items"]
            if op["status"] == "unknown"
        ]
        action = unknown["normalized_action"]
        assert action["parent_operation_id"] == amended["operation_id"]
        assert action["arguments"] == args
        data = {"content": [{"type": "text", "text": "Applied safely."}]}
        observed = resolve(b, unknown, data, False)
        assert observed.status_code == 200, observed.text
        b.connect()
        resume(b)
        assert (
            resource(b.client, b.path, ("succeeded", "failed", "waiting_approval"))["status"]
            == "succeeded"
        )
        assert [item["arguments"] for item in b.rounds] == [args]
        receipt = next(m for m in b.messages[-1]["messages"] if m.get("tool_call_id") == "ping")
        assert json.loads(receipt["content"])["reviewed_arguments"] == args
        assert "Applied safely." in receipt["content"]


def test_old_pending_revision_does_not_follow_an_edit_to_a_new_connection(tmp_path):
    with sample(tmp_path) as b:
        original = review(b)
        decide(b, original, "edit", "new-args", edited_args={"record": "fresh"})
        amended = pending(b, 2)
        b.restart()
        assert pending(b, 2) == amended
        b.connect()
        decide(b, amended, "approve", "stale")
        after = resource(b.client, b.path, FINISHED)
        assert after["status"] in ("succeeded", "failed", "paused")
        assert not b.rounds
