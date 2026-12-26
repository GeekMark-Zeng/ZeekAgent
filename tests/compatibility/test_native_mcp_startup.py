"""A reviewed MCP startup can lose its response, never its operation identity."""

import json
import os
import secrets
from contextlib import contextmanager

import pytest

from tests.compatibility.native_service import API, post, resource
from tests.compatibility.test_native_mcp_lazy import connections, new_session
from tests.compatibility.test_native_mcp_questions import Bridge, sample
from tests.compatibility.test_native_mcp_questions import pytestmark as pytestmark
from tests.compatibility.test_native_runtime import FINAL


def connect(b):
    return b.client.post(
        API + b.server + "/connections",
        headers={"Idempotency-Key": secrets.token_hex(16)},
        json={"session_id": b.session, "execution_context": {"mode": "trusted_local"}},
    )


def resume(b, job):
    return b.client.post(
        API + "/jobs/" + job["id"] + "/resume",
        headers={"If-Match": f'"{job["version"]}"', "Idempotency-Key": secrets.token_hex(16)},
        json={"expected_version": job["version"]},
    )


def reconcile(b, op, outcome, result=None):
    evidence = json.dumps({"operation": op["id"], "action": op["action_digest"]})
    proof = (
        b.client.post(
            API + "/artifacts",
            headers={"Idempotency-Key": secrets.token_hex(16)},
            data={"purpose": "evidence"},
            files={"file": ("observation.json", evidence.encode(), "application/json")},
        )
        .raise_for_status()
        .json()
    )
    return b.client.post(
        API + "/operations/" + op["id"] + "/resolutions",
        headers={"If-Match": f'"{op["version"]}"', "Idempotency-Key": secrets.token_hex(16)},
        json={
            "outcome": outcome,
            "expected_version": op["version"],
            "action_digest": op["action_digest"],
            "result": result,
            "note": "Checked the server record for this connection.",
            "evidence_artifact_ids": [proof["id"]],
        },
    )


@contextmanager
def interrupted(tmp_path, monkeypatch, *, terminate=False):
    respond = Bridge.mcp
    pending = False

    def disconnect(self, method, path, message):
        nonlocal pending
        if pending and message["method"] == "tools/list":
            pending = False
            self.sent.set()
            if terminate:
                self.release.wait(timeout=12)
            return None
        return respond(self, method, path, message)

    monkeypatch.setattr(Bridge, "mcp", disconnect)
    with sample(tmp_path, suspend_at=1 if terminate else None, unbound=True) as b:
        new_session(b)
        (row,) = connections(b)
        path = "/jobs/" + row["job_id"]
        job = resource(b.client, path, FINAL)
        assert job["status"] == "waiting_approval"
        (approval,) = job["approval_ids"]
        pending = True
        ticket = b.approve(approval)
        assert b.sent.wait(timeout=8)
        if terminate:
            b.restart()
            b.release.set()
        failed = resource(b.client, path, FINAL)
        assert failed["status"] == "recovery_required"
        operation = resource(b.client, "/operations/" + ticket["operation_id"])
        assert operation["status"] == "unknown"
        assert operation["job_id"] == failed["id"]
        assert operation["target"]["connection_id"] == row["id"]
        calls = b.wire.copy()
        assert resume(b, failed).status_code == 409
        assert b.wire == calls
        yield b, failed, operation


def test_unknown_startup_blocks_a_new_job_until_reconciliation(tmp_path, monkeypatch):
    with interrupted(tmp_path, monkeypatch) as (b, job, _):
        before = b.wire.copy()
        blocked = connect(b)
        assert blocked.status_code == 409, blocked.json()
        assert blocked.json()["error"]["code"] == "operation_result_unknown"
        (row,) = connections(b)
        assert row["job_id"] == job["id"] and b.wire == before


def test_startup_reconciliation_requires_the_original_target_and_result(tmp_path, monkeypatch):
    with interrupted(tmp_path, monkeypatch) as (b, _, op):
        before = b.wire.copy()
        original = {"connection_id": op["target"]["connection_id"], "status": "ready"}
        for invalid in [
            {**original, "connection_id": "another"},
            {**original, "status": "disconnected"},
            {**original, "protocol_version": "2025-06-18"},
            None,
        ]:
            response = reconcile(b, op, "confirmed_succeeded", invalid)
            assert response.status_code == 422, response.json()
        assert resource(b.client, "/operations/" + op["id"]) == op
        assert b.wire == before


@pytest.mark.parametrize("terminate", [True, False])
def test_confirmed_startup_completes_disconnected_without_recreating_a_transport(
    tmp_path, monkeypatch, terminate
):
    with interrupted(tmp_path, monkeypatch, terminate=terminate) as (b, job, op):
        before = b.wire.copy()
        connection = op["target"]["connection_id"]
        original = {"connection_id": connection, "status": "ready"}
        resolution = reconcile(b, op, "confirmed_succeeded", original)
        assert resolution.status_code == 200, resolution.json()
        assert resolution.json()["status"] == "succeeded"
        assert resume(b, job).status_code == 202
        done = resource(b.client, "/jobs/" + job["id"], FINAL)
        assert done["status"] == "succeeded" and done["result"]["status"] == "disconnected"
        assert done["result"]["connection_id"] == connection
        (row,) = connections(b)
        assert row["status"] == "disconnected" and row.get("protocol_version") is None
        assert b.wire == before
        retry = connect(b).raise_for_status().json()
        assert retry["job_id"] != job["id"]
        assert resource(b.client, "/jobs/" + retry["job_id"], FINAL)["status"] == "waiting_approval"
        assert b.wire == before


def test_only_confirmed_nonexecution_can_retry_and_it_needs_another_review(tmp_path, monkeypatch):
    with interrupted(tmp_path, monkeypatch) as (b, job, op):
        before = b.wire.copy()
        result = reconcile(b, op, "confirmed_not_executed")
        assert result.status_code == 200 and result.json()["status"] == "not_started"
        assert resume(b, job).status_code == 202
        path = "/jobs/" + job["id"]
        waiting = resource(b.client, path, FINAL)
        assert waiting["status"] == "waiting_approval" and b.wire == before
        (review,) = waiting["approval_ids"]
        ticket = b.approve(review)
        assert ticket["operation_id"] == op["id"]
        assert ticket["request_version"] == result.json()["version"]
        assert resource(b.client, path, FINAL)["status"] == "succeeded"
        (row,) = connections(b)
        assert row["status"] == "ready" and row["job_id"] == job["id"]
        assert not b.rounds


def test_renewed_startup_requires_distinct_approval_and_request_versions(tmp_path, monkeypatch):
    with interrupted(tmp_path, monkeypatch) as (b, job, op):
        before = b.wire.copy()
        result = reconcile(b, op, "confirmed_not_executed").raise_for_status().json()
        assert resume(b, job).status_code == 202
        waiting = resource(b.client, "/jobs/" + job["id"], FINAL)
        assert waiting["status"] == "waiting_approval"
        (review,) = waiting["approval_ids"]
        path = "/approvals/" + review
        ticket = resource(b.client, path)
        assert ticket["operation_id"] == op["id"]
        assert ticket["request_version"] == result["version"] != ticket["version"]
        for version in (ticket["version"], ticket["request_version"]):
            error = post(
                b.client,
                path + "/decisions",
                {
                    "decision": "approve",
                    "grant_scope": "none",
                    "expected_version": version,
                    "action_digest": ticket["action_digest"],
                },
                headers={"If-Match": f'"{version}"'},
                status=412,
            )
            assert error["error"]["code"] == "version_conflict"
            assert resource(b.client, path) == ticket
            assert b.wire == before


def test_aborting_startup_releases_the_server_but_cannot_resume_the_spent_job(
    tmp_path, monkeypatch
):
    with interrupted(tmp_path, monkeypatch) as (b, job, op):
        before = b.wire.copy()
        result = reconcile(b, op, "abort")
        assert result.status_code == 200 and result.json()["status"] == "failed"
        aborted = resource(b.client, "/jobs/" + job["id"])
        assert aborted["status"] == "failed"
        assert resume(b, aborted).status_code == 409
        retry = connect(b).raise_for_status().json()
        assert retry["job_id"] != job["id"]
        assert resource(b.client, "/jobs/" + retry["job_id"], FINAL)["status"] == "waiting_approval"
        assert b.wire == before


@pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_WINDOWS") != "1", reason="Requires the Windows broker."
)
def test_a_recorded_local_process_launch_cannot_be_declared_unexecuted(tmp_path):
    with sample(tmp_path) as b:
        local = post(
            b.client,
            "/mcp-servers",
            {
                "name": "stopped",
                "enabled": True,
                "write_scope": {"scope": "user"},
                "connection": {
                    "transport": "stdio",
                    "command": "node",
                    "args": ["-e", "process.stdin.once('data', () => process.exit(0))"],
                    "execution_mode": "trusted_local",
                },
            },
        )
        b.server = "/mcp-servers/" + local["id"]
        connection = connect(b).raise_for_status().json()
        path = "/jobs/" + connection["job_id"]
        pending = resource(b.client, path, FINAL)
        assert pending["status"] == "waiting_approval"
        (review,) = pending["approval_ids"]
        ticket = b.approve(review)
        job = resource(b.client, path, FINAL, seconds=20)
        assert job["status"] == "recovery_required"
        op = resource(b.client, "/operations/" + ticket["operation_id"])
        assert op["status"] == "unknown"
        blocked = reconcile(b, op, "confirmed_not_executed")
        assert (
            blocked.status_code == 409 and "recorded launch" in blocked.json()["error"]["message"]
        )
        assert resource(b.client, "/operations/" + op["id"]) == op
        assert reconcile(b, op, "abort").status_code == 200
        assert resource(b.client, path)["status"] == "failed"
