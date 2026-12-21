"""Exercise native execution through a separate service and a closed local model."""

import json
import os

import pytest

from tests.api.contracts import assert_design_schema
from tests.compatibility.native_service import (
    API,
    begin,
    local_model,
    native_client,
    provider,
    resource,
)
from tests.compatibility.test_native_acceptance import reviewer
from tests.compatibility.test_native_runtime import FINAL, messages, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires the native Windows service.",
)


def _tool_messages(request):
    return [json.loads(item["content"]) for item in request["messages"] if item["role"] == "tool"]


def _scope_request(request):
    if not any(
        t.get("function", {}).get("name") == "resolve_task_scope" for t in request.get("tools", ())
    ):
        return None
    return response(
        tool="resolve_task_scope",
        name="scope",
        action="keep",
        evidence="",
        write_scope=None,
        release_ids=[],
        question="",
    )


def test_create_and_edit_from_empty_workspace_preserves_checkpoint_diff(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    received = []

    def develop(request):
        if scope := _scope_request(request):
            return scope
        if reviewer(request):
            return response(tool="report_missing_evidence", reason="No tests executed.")
        results = _tool_messages(request)
        received.append(results)
        step = len(results)
        if step == 0:
            return response(tool="read", name="ls", directory=".")
        if step == 1:
            return response(tool="write", name="make", path="README.md", content="# Initial\n")
        if step == 2:
            return response(tool="read", name="check", path="README.md")
        if step == 3:
            return response(
                tool="edit",
                name="edit",
                path="README.md",
                expected_digest=results[-1].get("digest", "sha256:" + "1" * 64),
                edits=[{"old_text": "Initial", "new_text": "Updated"}],
            )
        if step == 4:
            return response(
                tool="write", name="test", path="tests/test_main.py", content="assert 1 + 1 == 2\n"
            )
        return response("README and test added.")

    profile = tmp_path / "profile"
    with local_model(route(develop)) as (endpoint, _):
        with native_client(profile) as client:
            provider(client, endpoint, tools=True)
            first = begin(
                client, "Create the README and tests.", project, permission_level="workspace_full"
            )
            path = run_path(first)
            run = resource(client, path, FINAL)
            assert len(received) == 6, (run.get("reason"), received[-1:] or None)
            assert received[-1][0]["entries"] == []
            assert received[-1][2]["text"] == "# Initial\n", received[-1]
            assert received[-1][3]["status"] == "updated"
            assert (project / "README.md").read_bytes() == b"# Updated\n"
            assert (project / "tests/test_main.py").read_bytes() == b"assert 1 + 1 == 2\n"
            changes = resource(client, path + "/changes")
            assert_design_schema("RunChanges", changes)
            assert sorted(item["path"] for item in changes["files"]) == [
                "README.md",
                "tests/test_main.py",
            ]
            assert len([m for m in messages(client, first) if m["role"] == "tool"]) == 5
            resource(client, f"/jobs/{first['title_job_id']}", FINAL)
        (project / "README.md").write_bytes(b"# Manual edit\n")
        with native_client(profile) as client:
            response_data = (
                client.get(
                    API + path + "/change-diff",
                    params={
                        "path": "README.md",
                        "checkpoint_id": run["checkpoint_ref"]["checkpoint_id"],
                    },
                )
                .raise_for_status()
                .json()
            )
            assert_design_schema("FileChangePreview", response_data)
            assert "+# Updated" in response_data["diff"]
            assert "Manual edit" not in response_data["diff"]
            assert len(received) == 6


def test_same_name_artifact_from_other_session_is_not_projectable(tmp_path):
    calls = []
    stolen = None

    def request(data):
        if stolen is None:
            return response("Hello")
        results = _tool_messages(data)
        calls.append(results)
        if not results:
            return response(tool="search_tools", name="discover", query="read_artifact", load=True)
        if len(results) == 1:
            return response(tool="read", artifact_id=stolen)
        return response("The attachment is unavailable.")

    with local_model(route(request)) as (endpoint, _), native_client(tmp_path / "native") as client:
        provider(client, endpoint, tools=True)
        first = begin(client, "Hello")
        resource(client, run_path(first), FINAL)
        data = {"purpose": "message", "session_id": first["session"]["id"]}
        answer = client.post(
            API + "/artifacts",
            files={"file": ("notes.txt", b"other-session-contents", "text/plain")},
            data=data,
            headers={"Idempotency-Key": "other-session"},
        )
        assert answer.status_code == 201, answer.text
        stolen = answer.json()["id"]
        second = begin(client, "Inspect the note.")
        run = resource(client, run_path(second), FINAL)
        assert run["status"] == "succeeded", run.get("reason")
        assert "error" in calls[-1][-1] and "other-session-contents" not in str(calls)


def test_stale_digest_conflict_never_replaces_the_intervening_edit(tmp_path):
    project = tmp_path / "project"
    project.mkdir()
    target = project / "README.md"
    target.write_bytes(b"original")
    replies = []

    def develop(request):
        if scope := _scope_request(request):
            return scope
        if reviewer(request):
            return response(tool="report_missing_evidence", reason="The input was edited.")
        results = _tool_messages(request)
        replies.append(results)
        if not results:
            return response(tool="read", name="observe", path=target.name)
        if len(results) == 1:
            target.write_bytes(b"user edit")
            return response(
                tool="write",
                name="change",
                path=target.name,
                content="unintended overwrite",
                expected_digest=results[0]["digest"],
            )
        return response("The file changed.")

    with local_model(route(develop)) as (endpoint, _), native_client(tmp_path / "native") as client:
        provider(client, endpoint, tools=True)
        first = begin(client, "Review this note.", project, permission_level="workspace_full")
        resource(client, run_path(first), FINAL)
        assert len(replies) == 3 and "error" in replies[-1][1], replies
        assert target.read_bytes() == b"user edit"
        assert resource(client, run_path(first) + "/changes")["total"] == 0
