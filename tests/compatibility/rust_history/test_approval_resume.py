"""Pending legacy approvals stay dormant until a fresh, in-scope user decision."""

import asyncio
import json
import os
import shutil
import sqlite3
from contextlib import closing, contextmanager

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility import native_service
from tests.compatibility.native_service import (
    API,
    SUFFIX,
    local_model,
    native_client,
    post,
    resource,
)
from tests.compatibility.rust_history.current26 import ANSWER, NOTE, capture, stopped_copy
from tests.compatibility.rust_history.cutover import prepare_arguments
from tests.compatibility.rust_history.test_coordination import migrate
from tests.compatibility.test_native_acceptance import assignment, reviewer
from tests.compatibility.test_native_coordination import wait_for
from tests.compatibility.test_native_files import _scope_request
from tests.compatibility.test_native_provider_edit import patch
from tests.compatibility.test_native_runtime import FINAL, response
from tooling.migration.profile_export import export_profile

pytestmark = pytest.mark.skipif(
    os.getenv("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires native Windows service and offline converter.",
)


def restored(root, endpoint, *, constrained=False, state="waiting_approval"):
    source = root / "profile"
    original = asyncio.run(capture(root, answer=False, state=state, endpoint=endpoint))
    if constrained:
        # This synthetic source only offers rejection. Import cannot add approval.
        with closing(sqlite3.connect(original)) as db, db:
            changed = db.execute(
                "UPDATE zeek_approvals SET snapshot_json=json_set(snapshot_json,"
                "'$.allowed_decisions',"
                "json_array('reject')) WHERE status='pending'"
            )
            assert changed.rowcount == 1
    backup = stopped_copy(original)
    target, assets, package = root / "converted", root / "assets", root / "package"
    assets.mkdir()
    for name in ("agents", "blobs"):
        if (source / name).is_dir():
            shutil.copytree(source / name, assets / name)
    shutil.copyfile(source / "config.yaml", assets / "config.yaml")
    digest = export_profile(backup, assets, package)
    with (package / "checkpoints.ndjson").open("rb") as records:
        run = json.loads(records.readline())["snapshot"]
    current = migrate(target, "import", "--package", package, "--manifest-sha256", digest)
    if state == "withdrawn_approval":
        assert run["status"] == "cancelled"
        resumed = current
    else:
        assert "legacy_execution_requires_review" in current["review"]["blockers"]
        resumed = migrate(
            target,
            "prepare-resume",
            "--package",
            package,
            "--session-id",
            run["session_id"],
            "--run-id",
            run["id"],
            "--review-sha256",
            current["review_sha256"],
        )
    assert not resumed["review"]["blockers"]
    bound = migrate(
        target,
        "cutover-prepare",
        *prepare_arguments(
            source,
            backup,
            native_service.BIN / f"zeekagent-server{SUFFIX}",
            resumed["review_sha256"],
        ),
    )
    identity = bound["binding_sha256"]
    assert migrate(target, "cutover-verify", "--binding-sha256", identity)["stage"] == "verified"
    assert migrate(target, "cutover-activate", "--binding-sha256", identity)["stage"] == "active"
    return target, run


def reply(method, path, body):
    assert method == "POST" and path == "/v1/chat/completions"
    if scope := _scope_request(body):
        return scope
    if reviewer(body):
        return response(tool="report_missing_evidence", reason="Read-only historical task.")
    return response("Review recorded.")


def decide(client, item, choice, *, status=200, version=None, scope="none"):
    return post(
        client,
        "/approvals/" + item["id"] + "/decisions",
        {
            "expected_version": item["request_version"],
            "action_digest": item["action_digest"],
            "decision": choice,
            "grant_scope": scope,
        },
        headers={"If-Match": f'"{version or item["version"]}"'},
        status=status,
    )


@contextmanager
def pending(root, *, constrained=False):
    with local_model(reply) as (endpoint, calls):
        target, previous = restored(root, endpoint, constrained=constrained)
        path = "/runs/" + previous["id"]
        (key,) = previous["pending_approval_ids"]
        with native_client(target) as client:
            current = resource(client, path)
            assert current["status"] == "waiting_approval"
            assert current["session_id"] == previous["session_id"]
            assert current["generation"] == previous["generation"]
            assert current["checkpoint_ref"] != previous["checkpoint_ref"]
            item = resource(client, "/approvals/" + key)
            assert_design_schema("Approval", item)
            assert item["status"] == "pending" and item["version"] > 1
            assert item["allowed_grant_scopes"] == ["none"] and not calls
        with native_client(target) as client:
            assert resource(client, "/approvals/" + key) == item and not calls
            yield client, path, item, calls


def test_a_rejection_only_review_cannot_acquire_an_approval_during_conversion(tmp_path):
    with pending(tmp_path, constrained=True) as (client, path, item, calls):
        assert item["allowed_decisions"] == ["reject"]
        decide(client, item, "approve", status=422)
        assert resource(client, path)["status"] == "waiting_approval" and not calls


def test_previously_cancelled_approval_is_readable_but_never_reopened(tmp_path):
    with local_model(reply) as (endpoint, calls):
        target, previous = restored(tmp_path, endpoint, state="withdrawn_approval")
        with native_client(target) as client:
            run = resource(client, "/runs/" + previous["id"])
            assert run["status"] == "cancelled" and not run["pending_approval_ids"]
            (old,) = resource(client, "/approvals?run_id=" + run["id"])["items"]
            assert old["status"] == "superseded"
            decide(client, old, "approve", status=409)
            assert not calls


@pytest.mark.parametrize("verify", [False, True], ids=["no-evidence", "new-inspection"])
def test_active_development_preserves_the_first_write_while_waiting_for_an_answer(tmp_path, verify):
    def inspect(method, path, body):
        if not verify or not reviewer(body):
            return reply(method, path, body)
        if body["messages"][-1]["role"] != "tool":
            return response(tool="read_file", name="inspect-restored-note", path="note.txt")
        assert "First committed attachment." in str(body["messages"][-1]["content"])
        return response(
            tool="submit_verification",
            name="verify-restored-note",
            observations=[
                {
                    "criterion_id": criterion["criterion_id"],
                    "finding": "The requested note has been kept unchanged.",
                    "citations": [
                        {
                            "path": "note.txt",
                            "quote": "First committed attachment.",
                            "start_line": 1,
                        }
                    ],
                }
                for criterion in assignment(body)["assigned"]
            ],
        )

    with local_model(inspect) as (endpoint, calls):
        target, previous = restored(tmp_path, endpoint, state="waiting_input")
        path = "/runs/" + previous["id"]
        session = "/sessions/" + previous["session_id"]
        note = tmp_path / "project" / "note.txt"
        before = note.stat().st_mtime_ns
        with native_client(target) as client:
            run = resource(client, path)
            assert run["status"] == "waiting_input" and not calls
            (dev,) = resource(client, session + "/developments")["items"]
            assert dev["id"] == run["development_id"] == previous["development_id"]
            assert dev["active_run_id"] == run["id"]
            (question,) = resource(client, path + "/questions")["items"]
            assert question["status"] == "pending"
        with native_client(target) as client:
            assert not calls and resource(client, path) == run
            post(
                client,
                path + "/inputs",
                {
                    "kind": "answer",
                    "question_id": question["id"],
                    "expected_generation": run["generation"],
                    "input": {"content_blocks": [{"type": "text", "text": ANSWER}]},
                },
                headers={"If-Match": f'"{run["version"]}"'},
                status=202,
            )
            final = resource(client, path, ("succeeded", "failed", "recovery_required", "paused"))
            assert calls and ANSWER in str(calls[0]), final.get("reason")
            assert final["status"] == ("succeeded" if verify else "failed"), final.get("reason")
            if not verify:
                assert final["reason"] == "Verification did not establish all requirements."
            assert final["development_id"] == dev["id"]
            assert note.read_text("utf-8") == NOTE and note.stat().st_mtime_ns == before


def next_boundary(client, path, item):
    return wait_for(
        client,
        path,
        lambda run: (
            run["status"] in FINAL
            and run["status"] != "waiting_approval"
            or bool(set(run["pending_approval_ids"]) - {item["id"]})
        ),
    )


def test_a_rejected_imported_read_finishes_without_disclosing_any_bytes(tmp_path):
    with pending(tmp_path) as (client, path, item, calls):
        decide(client, item, "approve", status=412, version=1)
        decide(client, item, "approve", status=422, scope="session")
        assert not calls
        result = decide(client, item, "reject")
        assert result["approval"]["status"] == "rejected" and not result["grant_id"]
        terminal = next_boundary(client, path, item)
        assert terminal["status"] in {"succeeded", "failed"}, terminal.get("reason")
        assert calls and "The user rejected this action." in str(calls)
        assert "No permission yet." not in str(calls)


def test_permission_reduction_blocks_the_old_imported_approval(tmp_path):
    with pending(tmp_path) as (client, path, item, calls):
        session_path = "/sessions/" + resource(client, path)["session_id"]
        session = resource(client, session_path)
        client.patch(
            API + session_path,
            json={"permission_level": "workspace_readonly"},
            headers={"If-Match": f'"{session["version"]}"'},
        ).raise_for_status()
        decide(client, item, "approve", status=409)
        assert not calls and resource(client, path)["status"] == "waiting_approval"


def test_replacing_the_frozen_provider_cannot_redirect_the_resumed_read(tmp_path):
    with pending(tmp_path) as (client, path, item, calls), local_model(reply) as (new, received):
        (selected,) = [row for row in resource(client, "/providers")["items"] if row["enabled"]]
        definition = {**selected["definition"], "base_url": new}
        patch(client, selected, definition=definition).raise_for_status()
        decide(client, item, "reject")
        final = next_boundary(client, path, item)
        assert final["status"] in {"failed", "paused", "recovery_required"}
        assert not calls and not received


def test_a_changed_user_agent_cannot_inherit_the_builtin_upgrade(tmp_path):
    with pending(tmp_path) as (client, path, item, calls):
        (agent,) = [
            row
            for row in resource(client, "/agents")["items"]
            if row["source"]["qualified_name"] == "user:zeekagent"
        ]
        definition = {**agent["definition"], "system_prompt": "Different project instructions."}
        client.patch(
            API + "/agents/" + agent["id"],
            json={"definition": definition},
            headers={"If-Match": f'"{agent["version"]}"', "Idempotency-Key": "change-agent"},
        ).raise_for_status()
        decide(client, item, "reject")
        final = next_boundary(client, path, item)
        assert final["status"] in {"failed", "paused", "recovery_required"}
        assert not calls


def test_stopping_an_imported_run_permanently_withdraws_its_pending_review(tmp_path):
    with pending(tmp_path) as (client, path, item, calls):
        run = resource(client, path)
        post(
            client,
            path + "/cancel",
            {"expected_version": run["version"], "expected_generation": run["generation"]},
            status=202,
            headers={"If-Match": f'"{run["version"]}"'},
        )
        assert resource(client, path, FINAL)["status"] == "cancelled"
        after = resource(client, "/approvals/" + item["id"])
        assert after["status"] == "superseded"
        decide(client, after, "approve", status=409)
        assert not calls


def test_approved_imported_read_still_obeys_the_native_external_file_restriction(tmp_path):
    with pending(tmp_path) as (client, path, item, calls):
        first = decide(client, item, "approve")
        assert not first["grant_id"]
        terminal = next_boundary(client, path, item)
        assert terminal["status"] in {"succeeded", "failed"}, terminal.get("reason")
        assert calls and "No permission yet." not in str(calls)
        assert any(item["role"] == "tool" for item in calls[0][2]["messages"])
