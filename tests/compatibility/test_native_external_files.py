"""External filesystem approval through the real service and an offline loopback model."""

import hashlib
import json
import os
from contextlib import ExitStack, contextmanager
from itertools import count
from types import SimpleNamespace

import pytest

from tests.compatibility.native_service import (
    API,
    begin,
    local_model,
    native_client,
    post,
    provider,
    resource,
)
from tests.compatibility.test_native_acceptance import reviewer
from tests.compatibility.test_native_coordination import wait_for
from tests.compatibility.test_native_files import _scope_request, _tool_messages
from tests.compatibility.test_native_runtime import FINAL, response, route, run_path

pytestmark = pytest.mark.skipif(
    os.environ.get("ZEEK_NATIVE_HTTP") != "1" or os.name != "nt",
    reason="Requires the native Windows service.",
)


@contextmanager
def requested(
    root,
    tool,
    arguments,
    *,
    workspace=True,
    permission="workspace_full",
    harness="sim",
    protected=None,
    agent=None,
    setup=None,
    **settings,
):
    project = root / "project" if workspace else None
    if project:
        project.mkdir(exist_ok=True)
    requests = []
    identifiers = count()

    def reply(body):
        if scope := _scope_request(body):
            return scope
        if reviewer(body):
            return response(tool="report_missing_evidence", reason="No project evidence provided.")
        offered = {entry["function"]["name"] for entry in body.get("tools", [])}
        call = f"tool_{next(identifiers)}"
        if not requests and tool not in offered and "search_tools" in offered:
            requests.append(body)
            return response(tool="search_tools", query=tool, load=True, name=call)
        if (
            not requests
            or len(requests) == 1
            and tool not in {entry["function"]["name"] for entry in requests[0].get("tools", [])}
        ):
            requests.append(body)
            return response(tool=tool, name=call, **arguments)
        requests.append(body)
        return response("Recorded.")

    with local_model(route(reply)) as (endpoint, _), ExitStack() as services:
        client = services.enter_context(native_client(root / "profile"))
        provider(client, endpoint, tools=True)
        if setup:
            setup()
        if protected is not None:
            post(client, "/workspaces", {"root_path": str(protected)})
        if agent:
            post(
                client,
                "/agents",
                {
                    "write_scope": {"scope": "user"},
                    "definition": {
                        "name": "zeekagent",
                        "type": "main",
                        "extends": "builtin",
                        "permission": agent,
                    },
                },
            )
        first = begin(
            client, "Hello.", project, permission_level=permission, harness_mode=harness, **settings
        )
        case = SimpleNamespace(
            client=client,
            path=run_path(first),
            requests=requests,
            session=first["session"]["id"],
            project=project,
        )

        def restart():
            services.close()
            case.client = services.enter_context(native_client(root / "profile"))

        case.restart = restart
        yield case


def pending(case):
    run = wait_for(
        case.client,
        case.path,
        lambda run: (
            bool(run["pending_approval_ids"])
            or (run["status"] in FINAL and run["status"] != "waiting_approval")
        ),
    )
    assert run["status"] == "waiting_approval", (
        run.get("reason"),
        _tool_messages(case.requests[-1]),
    )
    (key,) = run["pending_approval_ids"]
    return resource(case.client, "/approvals/" + key)


def decide(case, item, choice="approve", *, key=None, **options):
    return post(
        case.client,
        "/approvals/" + item["id"] + "/decisions",
        {
            "decision": choice,
            "expected_version": item["request_version"],
            "action_digest": item["action_digest"],
            "grant_scope": "none",
            **options,
        },
        key=key,
        status=200,
        headers={"If-Match": f'"{item["version"]}"'},
    )


def finished(case):
    final = resource(case.client, case.path, [s for s in FINAL if s != "waiting_approval"])
    if case.project and final["status"] == "failed":
        assert final["reason"] == "Verification did not establish all requirements."
    else:
        assert final["status"] == "succeeded", final.get("reason")
    return _tool_messages(case.requests[-1])[-1]


def again(case):
    case.requests.clear()
    previous = resource(case.client, case.path)
    action = {"development_action": "new", "harness_mode": "sim"}
    if previous["status"] != "succeeded":
        action = {"development_action": "continue", "development_id": previous["development_id"]}
    turn = post(
        case.client,
        "/sessions/" + case.session + "/turns",
        {
            "input": {"content_blocks": [{"type": "text", "text": "Hello again."}]},
            **action,
        },
        status=202,
    )
    case.path = "/runs/" + turn["run_id"]


def digest(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def test_unbound_conversation_reads_one_local_file_only_after_approval(tmp_path):
    note = tmp_path / "outside" / "note.txt"
    note.parent.mkdir()
    note.write_text("Authorized note", encoding="utf-8")
    with requested(tmp_path, "read", {"path": str(note)}, workspace=False) as case:
        ticket = pending(case)
        assert not ticket["high_risk"]
        assert ticket["allowed_grant_scopes"] == ["none", "session", "user"]
        assert ticket["target"]["path"] == str(note)
        assert "Authorized note" not in json.dumps(case.requests)
        decide(case, ticket)
        result = finished(case)
        assert result["text"] == "Authorized note"
        assert result["root_path"] == str(note.parent)
        assert result["authorization_operation_id"] == ticket["operation_id"]


def test_approved_external_creation_returns_an_artifact_without_a_project_change(tmp_path):
    path = tmp_path / "external" / "nested" / "note.txt"
    path.parent.parent.mkdir()
    with requested(tmp_path, "write", {"path": str(path), "content": "Approved."}) as case:
        ticket = pending(case)
        assert ticket["target"]["path"] == str(path)
        assert not path.parent.exists()
        decide(case, ticket)
        result = finished(case)
        assert path.read_bytes() == b"Approved."
        assert result["path"] == str(path)
        assert result["before_file_artifact_id"] is None
        artifact = result["after_file_artifact_id"]
        assert case.client.get(f"{API}/artifacts/{artifact}/content").content == b"Approved."
        assert resource(case.client, case.path + "/changes")["total"] == 0


@pytest.mark.parametrize("tool", ["read", "write"])
def test_identical_access_reuses_only_a_live_exact_grant(tmp_path, tool):
    path = tmp_path / "outside" / "note.txt"
    path.parent.mkdir()
    path.write_bytes(b"Unchanged")
    arguments = {"path": str(path)}
    if tool == "write":
        arguments.update(content="Unchanged", expected_digest=digest(path.read_bytes()))
    with requested(tmp_path, tool, arguments, workspace=(tool == "write")) as case:
        approval = decide(case, pending(case), grant_scope="session")
        first = finished(case)
        again(case)
        second = resource(case.client, case.path, FINAL)
        assert second["status"] != "waiting_approval"
        assert finished(case)["digest"] == first["digest"]
        revoked = case.client.delete(
            API + "/grants/" + approval["grant_id"], headers={"If-Match": '"1"'}
        )
        assert revoked.status_code == 204
        again(case)
        assert pending(case)["target"]["path"] == str(path)


@pytest.mark.parametrize(
    "tool,extra,high_risk",
    [
        ("read", {}, False),
        ("search_files", {"pattern": "*.txt"}, False),
        ("search_content", {"pattern": "Local marker"}, True),
    ],
)
def test_directory_search_uses_the_selected_root(tmp_path, tool, extra, high_risk):
    directory = tmp_path / "outside"
    directory.mkdir()
    (directory / "approved.txt").write_text("Local marker", encoding="utf-8")
    (tmp_path / "elsewhere.txt").write_text("Local marker", encoding="utf-8")
    key = "directory" if tool == "read" else "path"
    with requested(tmp_path, tool, {key: str(directory), **extra}, workspace=False) as case:
        ticket = pending(case)
        assert ticket["high_risk"] is high_risk
        if high_risk:
            assert ticket["allowed_grant_scopes"] == ["none"]
        decide(case, ticket)
        result = finished(case)
        assert result["root_path"] == str(directory)
        assert "approved.txt" in json.dumps(result)
        assert "elsewhere.txt" not in json.dumps(result)


def test_an_unbound_read_cannot_satisfy_explicit_verification(tmp_path):
    note = tmp_path / "external.txt"
    note.write_bytes(b"Shared text.")
    with requested(
        tmp_path, "read_file", {"path": str(note)}, workspace=False, verification_strategy="goal"
    ) as case:
        decide(case, pending(case))
        outcome = resource(case.client, case.path, ["failed", "succeeded"])
        assert outcome["status"] == "failed"
        assert "Independent verification requires" in outcome["reason"]
        assert _tool_messages(case.requests[-1])[-1]["text"] == "Shared text."


@pytest.mark.parametrize("tool", ["read", "write"])
def test_edited_target_always_requires_a_fresh_decision(tmp_path, tool):
    source = tmp_path / "original.txt"
    target = tmp_path / "reviewed.txt"
    args = {"path": str(source)}
    changed = {"path": str(target)}
    if tool == "read":
        source.write_bytes(b"Original private bytes")
        target.write_bytes(b"Authorized reading")
    else:
        args["content"] = "Proposed"
        changed["content"] = "Authorized change"
    with requested(tmp_path, tool, args, workspace=(tool == "write")) as case:
        first = pending(case)
        assert first["editable_args"] == args
        decide(case, first, "edit", edited_args=changed)
        replacement = pending(case)
        assert replacement["id"] != first["id"]
        assert replacement["target"]["path"] == str(target)
        assert replacement["edited_from_approval_id"] == first["id"]
        assert replacement["allowed_grant_scopes"] == ["none"]
        if tool == "write":
            assert not source.exists() and not target.exists()
        decide(case, replacement)
        result = finished(case)
        assert result["reviewed_arguments"] == changed
        if tool == "read":
            assert "Original private bytes" not in json.dumps(case.requests)
            assert result["text"] == "Authorized reading"
        else:
            assert not source.exists() and target.read_bytes() == b"Authorized change"


@pytest.mark.parametrize("tool", ["read", "write"])
def test_replacing_parent_invalidates_approval(tmp_path, tool):
    target = tmp_path / "outside" / "note.txt"
    target.parent.mkdir()
    arguments = {"path": str(target)}
    if tool == "write":
        arguments["content"] = "Proposed"
    else:
        target.write_bytes(b"Original")
    with requested(tmp_path, tool, arguments, workspace=(tool == "write")) as case:
        prior = pending(case)
        target.parent.rename(tmp_path / "archived")
        target.parent.mkdir()
        if tool == "read":
            target.write_bytes(b"Replacement")
        decide(case, prior)
        assert "error" in finished(case)
        if tool == "read":
            assert "Replacement" not in json.dumps(case.requests)
        else:
            assert not target.exists()


@pytest.mark.parametrize("tool", ["read", "write"])
def test_full_session_still_needs_a_single_use_decision_for_sensitive_names(tmp_path, tool):
    target = tmp_path / "outside" / ".env"
    target.parent.mkdir()
    args = {"path": str(target)}
    if tool == "write":
        args["content"] = "Unit test"
    else:
        target.write_bytes(b"Synthetic content")
    with requested(tmp_path, tool, args, workspace=(tool == "write"), permission="full") as case:
        ticket = pending(case)
        assert ticket["high_risk"] and ticket["allowed_grant_scopes"] == ["none"]
        decide(case, ticket, "reject")
        assert "error" in finished(case)
        if tool == "read":
            assert "Synthetic content" not in json.dumps(case.requests)
        else:
            assert not target.exists()


@pytest.mark.parametrize("tool", ["read", "write"])
def test_full_session_authorizes_an_ordinary_local_file(tmp_path, tool):
    target = tmp_path / "outside" / "plain.txt"
    target.parent.mkdir()
    args = {"path": str(target)}
    if tool == "write":
        args["content"] = "Changed"
    else:
        target.write_bytes(b"Observed")
    with requested(tmp_path, tool, args, workspace=(tool == "write"), permission="full") as case:
        assert resource(case.client, case.path, FINAL)["status"] != "waiting_approval"
        result = finished(case)
        if tool == "read":
            assert result["text"] == "Observed"
        else:
            assert result["digest"] == digest(target.read_bytes())
            assert target.read_bytes() == b"Changed"


@pytest.mark.parametrize("tool", ["read", "write"])
@pytest.mark.parametrize("location", ["profile", "registered", "private"])
def test_even_full_sessions_cannot_select_another_registered_or_reserved_tree(
    tmp_path, tool, location
):
    folder = tmp_path / location
    if location == "private":
        folder /= ".git"
    target = folder / "forbidden.txt"

    def seed():
        folder.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"Reserved content.")

    args = {"path": str(target)}
    if tool == "write":
        args.update(content="Invalid", expected_digest=digest(b"Reserved content."))
    with requested(
        tmp_path,
        tool,
        args,
        permission="full",
        protected=folder if location == "registered" else None,
        setup=seed,
    ) as case:
        assert "error" in finished(case)
        assert "Reserved content." not in json.dumps(case.requests)
        assert target.read_bytes() == b"Reserved content."


@pytest.mark.parametrize(
    "session,agent", [("workspace_readonly", None), ("full", "workspace_full")]
)
def test_a_hard_limit_cannot_be_elevated_by_an_approval(tmp_path, session, agent):
    target = tmp_path / "outside.txt"
    target.write_bytes(b"Restricted bytes.")
    with requested(
        tmp_path, "read", {"path": str(target)}, permission=session, agent=agent
    ) as case:
        assert "error" in finished(case)
        assert "Restricted bytes." not in json.dumps(case.requests)


@pytest.mark.parametrize("tool", ["read", "write"])
def test_edit_cannot_redirect_an_authorization_into_a_project(tmp_path, tool):
    target = tmp_path / "project" / "protected.txt"
    target.parent.mkdir()
    target.write_bytes(b"Local project bytes.")
    source = tmp_path / "outside.txt"
    original = {"path": str(source)}
    edited = {"path": str(target)}
    if tool == "write":
        original.update(content="Proposed")
        edited.update(content="Redirected", expected_digest=digest(target.read_bytes()))
    else:
        source.write_bytes(b"External bytes.")
    with requested(tmp_path, tool, original) as case:
        decide(case, pending(case), "edit", edited_args=edited)
        assert "error" in finished(case)
        assert target.read_bytes() == b"Local project bytes."
        assert "Local project bytes." not in json.dumps(case.requests)
        assert "External bytes." not in json.dumps(case.requests)


def test_a_replaced_file_does_not_inherit_the_previous_grant_even_for_identical_bytes(tmp_path):
    path = tmp_path / "note.txt"
    path.write_bytes(b"Original")
    with requested(tmp_path, "read", {"path": str(path)}, workspace=False) as case:
        prior = pending(case)
        decide(case, prior, grant_scope="session")
        assert finished(case)["text"] == "Original"
        path.rename(tmp_path / "saved.txt")
        path.write_bytes(b"Original")
        again(case)
        current = pending(case)
        assert current["action_digest"] != prior["action_digest"]


@pytest.mark.parametrize("tool", ["edit", "delete_file", "write"])
def test_destructive_actions_preserve_the_exact_before_and_after_bytes(tmp_path, tool):
    file = tmp_path / "outside.txt"
    before = b"Header\r\nPrevious text\r\n"
    file.write_bytes(before)
    arguments = {"path": str(file), "expected_digest": digest(before)}
    after = None
    if tool == "edit":
        arguments.update(edits=[{"old_text": "Previous", "new_text": "Final"}])
        after = b"Header\r\nFinal text\r\n"
    elif tool == "write":
        arguments.update(encoding="base64", content="AP9B")
        after = b"\x00\xffA"
    with requested(tmp_path, tool, arguments) as case:
        ticket = pending(case)
        assert file.read_bytes() == before
        decide(case, ticket)
        result = finished(case)
        assert result["status"] == "succeeded"
        original = result["before_file_artifact_id"]
        assert case.client.get(f"{API}/artifacts/{original}/content").content == before
        current = result["after_file_artifact_id"]
        if after is not None:
            assert result["digest"] == digest(after)
            assert case.client.get(f"{API}/artifacts/{current}/content").content == after
            assert file.read_bytes() == after
        else:
            assert result["digest"] is current is None and not file.exists()


def test_a_pending_approval_survives_restart_and_a_repeated_decision_preserves_later_changes(
    tmp_path,
):
    target = tmp_path / "external.txt"
    with requested(tmp_path, "write", {"path": str(target), "content": "Authorized"}) as case:
        prior = pending(case)
        case.restart()
        assert pending(case) == prior and not target.exists()
        decision = decide(case, prior, key="acknowledge")
        result = finished(case)
        assert result["operation_id"] == prior["operation_id"]
        assert target.read_bytes() == b"Authorized"
        target.write_bytes(b"Newer bytes")
        case.restart()
        assert decide(case, prior, key="acknowledge") == decision
        op = resource(case.client, "/operations/" + prior["operation_id"])
        assert op["status"] == "succeeded" and op["result"] == result
        assert target.read_bytes() == b"Newer bytes"


def test_a_directory_search_does_not_override_private_descendant_exclusions(tmp_path):
    folder = tmp_path / "outside"
    private = folder / ".codex"
    private.mkdir(parents=True)
    (private / "note.txt").write_bytes(b"Marker private descendant.")
    (folder / "note.txt").write_bytes(b"Marker visible descendant.")
    args = {"path": str(folder), "pattern": "Marker"}
    with requested(tmp_path, "search_content", args, workspace=False) as case:
        decide(case, pending(case))
        result = json.dumps(finished(case))
        assert "Marker visible descendant." in result
        assert "Marker private descendant." not in result


def test_registering_the_target_as_a_project_cancels_external_authority(tmp_path):
    folder = tmp_path / "incoming"
    folder.mkdir()
    path = folder / "private.txt"
    path.write_bytes(b"New project content.")
    with requested(tmp_path, "read", {"path": str(path)}, workspace=False) as case:
        prior = pending(case)
        post(case.client, "/workspaces", {"root_path": str(folder)})
        decide(case, prior)
        assert "error" in finished(case)
        assert "New project content." not in json.dumps(case.requests)


def test_unbound_discovery_does_not_offer_writes(tmp_path):
    seen = []

    def reply(body):
        seen.append(body)
        if len(seen) == 1:
            return response(tool="search_tools", query="write_file", load=True)
        return response("Unavailable.")

    with local_model(route(reply)) as (endpoint, _), native_client(tmp_path / "profile") as client:
        provider(client, endpoint, tools=True)
        session = begin(client, "Hello.", permission_level="full")
        assert resource(client, run_path(session), FINAL)["status"] == "succeeded"
        assert len(seen) == 2
        for request in seen:
            tools = {item["function"]["name"] for item in request["tools"]}
            assert tools.isdisjoint({"write", "edit", "write_file", "edit_file", "delete_file"})
        assert "error" in _tool_messages(seen[-1])[-1]


@pytest.mark.parametrize("scope", ["session", "user"])
def test_an_unbound_grant_applies_only_to_its_chosen_scope(tmp_path, scope):
    path = tmp_path / "common.txt"
    path.write_bytes(b"Selected ordinary file.")
    with requested(tmp_path, "read", {"path": str(path)}, workspace=False) as case:
        decide(case, pending(case), grant_scope=scope)
        assert finished(case)["text"] == "Selected ordinary file."
        case.requests.clear()
        second = begin(case.client, "Next conversation.", permission_level="workspace_full")
        case.path = run_path(second)
        final = resource(case.client, case.path, FINAL)
        if scope == "user":
            assert final["status"] == "succeeded"
            assert finished(case)["text"] == "Selected ordinary file."
        else:
            assert final["status"] == "waiting_approval"
