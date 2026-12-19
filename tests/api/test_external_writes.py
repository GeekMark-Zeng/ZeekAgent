"""External regular-file effects honor reviews, exact grants, and durable evidence."""

import asyncio
import json
import threading

import pytest

from tests.api.test_external_reads import decision
from tests.api.test_permission_settings import patch
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service
from tests.runtime.test_file_tools import tool_stream
from tests.session_seeds import seed_session
from zeekagent.adapters.filesystem.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.adapters.filesystem.internal.integrations.file_writes import FileWrites
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest


async def writer_session(client, root, key, permission="workspace_full"):
    root.mkdir()
    workspace = await client.post(
        "/api/v1/workspaces",
        headers={"Idempotency-Key": key + "-workspace"},
        json={"root_path": str(root)},
    )
    assert workspace.status_code == 201, workspace.text
    response = await seed_session(
        client,
        headers={"Idempotency-Key": key},
        json={
            "workspace_id": workspace.json()["id"],
            "execution_mode": "trusted_local",
            "permission_level": permission,
        },
    )
    assert response.status_code == 201, response.text
    async with asyncio.timeout(8):
        while True:
            copy = (
                await client.get(f"/api/v1/working-copies/{response.json()['working_copy_id']}")
            ).json()
            assert copy["status"] not in {"failed", "recovery_required"}, copy
            if copy["status"] == "ready":
                return response
            await asyncio.sleep(0.01)


@pytest.fixture
async def external_writer(running_service, tmp_path_factory, monkeypatch):
    app, client, probe, _ = running_service
    folder = tmp_path_factory.mktemp("external-writes").resolve()
    target = folder / "document.txt"
    target.write_bytes(b"original content")
    path = app.state.settings.data_dir / "config.yaml"
    config = json.loads(path.read_text())
    config["providers"]["test"]["definition"]["model_profiles"][0]["context_window_tokens"] = (
        32768 + config["providers"]["test"]["definition"]["model_profiles"][0]["max_output_tokens"]
    )
    path.write_text(json.dumps(config))
    agent = await client.post(
        "/api/v1/agents",
        headers={"Idempotency-Key": "writer"},
        json={
            "write_scope": {"scope": "user"},
            "definition": {
                "name": "zeekagent",
                "type": "main",
                "description": "Modify authorized files.",
                "permission": "full",
                "system_prompt": "Use the requested file tools.",
                "tools": ["write_file", "edit_file", "delete_file", "read_file"],
            },
        },
    )
    assert agent.status_code == 201, agent.text
    response = await writer_session(
        client, folder.with_name(folder.name + "-workspace"), "writer-session"
    )
    assert response.status_code == 201, response.text
    reads = []
    original = ReadOnlyFiles.bytes

    def observed(files, relative, control):
        if files.root == folder:
            reads.append(relative)
        return original(files, relative, control)

    monkeypatch.setattr(ReadOnlyFiles, "bytes", observed)
    return app, client, probe, response.json()["id"], target, reads


async def write_turn(fixture, arguments, *, name="write_file", key="write"):
    _, client, probe, session, _, _ = fixture
    probe.outputs.append(tool_stream([(name, arguments)]))
    response = await create_turn(client, session, key)
    assert response.status_code == 202, response.text
    return await wait_status(
        client,
        response.json()["run_id"],
        {"waiting_approval", "succeeded", "failed", "recovery_required"},
    )


@pytest.mark.parametrize("kind", ["create", "overwrite", "edit", "delete", "reject"])
async def test_review_gates_external_effect_and_preserves_binary_evidence(external_writer, kind):
    _, client, probe, _, target, reads = external_writer
    name = "edit_file" if kind == "edit" else "delete_file" if kind == "delete" else "write_file"
    arguments = {"path": str(target), "expected_digest": content_digest(b"original content")}
    expected = b"new content"
    if kind == "create":
        target = target.parent / "new/nested/file.bin"
        arguments = {"path": str(target), "encoding": "base64", "content": "AP8="}
        expected = b"\x00\xff"
    elif kind == "edit":
        arguments["edits"] = [{"old_text": "original", "new_text": "new"}]
    elif kind != "delete":
        arguments["content"] = "new content"
    run = await write_turn(external_writer, arguments, name=name)
    assert run["status"] == "waiting_approval", run
    assert reads == []
    assert not target.exists() if kind == "create" else target.read_bytes() == b"original content"
    approval = (await client.get(f"/api/v1/approvals/{run['pending_approval_ids'][0]}")).json()
    assert not approval["high_risk"]
    await decision(client, run, action="reject" if kind == "reject" else "approve")
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    operation = (await client.get(f"/api/v1/operations/{approval['operation_id']}")).json()
    assert operation["execution_context"]["working_copy_id"] is None
    if kind == "reject":
        assert target.read_bytes() == b"original content" and reads == []
        assert operation["status"] == "not_started"
        return
    assert operation["status"] == "succeeded"
    result = operation["result"]
    assert result["path"] == str(target)
    if kind != "create":
        before = await client.get(f"/api/v1/artifacts/{result['before_file_artifact_id']}/content")
        assert before.status_code == 200 and before.content == b"original content"
    if kind != "delete":
        assert target.read_bytes() == expected
        after = await client.get(f"/api/v1/artifacts/{result['after_file_artifact_id']}/content")
        assert after.status_code == 200 and after.content == expected
        assert result["digest"] == content_digest(expected)
    else:
        assert not target.exists() and result["after_file_artifact_id"] is None
    assert "operation_id" in json.dumps(probe.requests[-1]["messages"])


@pytest.mark.parametrize("change", ["content", "permission", "root"])
async def test_external_review_does_not_override_changed_target_or_ceiling(external_writer, change):
    app, client, _, session, target, reads = external_writer
    arguments = {
        "path": str(target),
        "content": "new",
        "expected_digest": content_digest(b"original content"),
    }
    run = await write_turn(external_writer, arguments)
    assert run["status"] == "waiting_approval", run
    if change == "content":
        target.write_bytes(b"changed by user")
    elif change == "permission":
        assert (
            await patch(
                client,
                f"/api/v1/sessions/{session}",
                {"permission_level": "workspace_readonly"},
                "revoke",
            )
        ).status_code == 200
    else:
        target.parent.rename(target.parent.with_name(target.parent.name + "-old"))
        target.parent.mkdir()
        target.write_bytes(b"replacement root")
    await decision(client, run)
    final = await wait_status(client, run["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert target.read_bytes() != b"new"
    assert reads == []


@pytest.mark.parametrize("target_kind", ["service", "workspace", "link", "relative"])
async def test_external_write_rejects_protected_or_invalid_targets(
    external_writer, target_kind, monkeypatch
):
    app, client, _, session, target, reads = external_writer
    if target_kind == "service":
        target = app.state.settings.data_dir / "new.txt"
    elif target_kind == "workspace":
        response = await client.post(
            "/api/v1/workspaces",
            headers={"Idempotency-Key": "protect"},
            json={"root_path": str(target.parent)},
        )
        assert response.status_code == 201, response.text
    elif target_kind == "link":
        from pathlib import Path

        original = Path.is_symlink
        monkeypatch.setattr(Path, "is_symlink", lambda path: path == target or original(path))
    arguments = {
        "path": "relative.txt" if target_kind == "relative" else str(target),
        "content": "forbidden",
    }
    fixture = external_writer
    if target_kind == "relative":
        response = await seed_session(
            client,
            headers={"Idempotency-Key": "relative-without-workspace"},
            json={"workspace_id": None, "execution_mode": "trusted_local"},
        )
        assert response.status_code == 201, response.text
        fixture = (*external_writer[:3], response.json()["id"], *external_writer[4:])
    run = await write_turn(fixture, arguments)
    assert run["status"] == "succeeded", run
    assert (
        not target.exists()
        if target_kind == "service"
        else target.read_bytes() == b"original content"
    )
    assert reads == []


async def test_unknown_external_effect_stops_followup_model(external_writer, monkeypatch):
    app, client, probe, _, target, _ = external_writer
    original = FileWrites.apply

    def lost_receipt(self, prepared, control):
        original(self, prepared, control)
        raise OSError("The effect receipt was lost.")

    monkeypatch.setattr(FileWrites, "apply", lost_receipt)
    run = await write_turn(
        external_writer,
        {
            "path": str(target),
            "content": "applied",
            "expected_digest": content_digest(b"original content"),
        },
    )
    assert run["status"] == "waiting_approval", run
    await decision(client, run)
    final = await wait_status(client, run["id"], {"recovery_required", "succeeded", "failed"})
    assert final["status"] == "recovery_required", final
    assert target.read_bytes() == b"applied"
    assert len(probe.requests) == 1
    operations = (await client.get(f"/api/v1/runs/{run['id']}/operations")).json()["items"]
    assert len(operations) == 1 and operations[0]["status"] == "unknown"
    response = await writer_session(
        client, target.parent.with_name(target.parent.name + "-other-workspace"), "another-writer"
    )
    assert response.status_code == 201, response.text
    other_fixture = (*external_writer[:3], response.json()["id"], *external_writer[4:])
    second = await write_turn(
        other_fixture,
        {
            "path": str(target),
            "content": "must not run",
            "expected_digest": content_digest(b"applied"),
        },
        key="blocked-second",
    )
    assert second["status"] == "waiting_approval", second
    await decision(client, second, key="approve-second")
    # Include serialized reconciliation transactions under parallel test load.
    blocked = await wait_status(
        client, second["id"], {"recovery_required", "succeeded", "failed"}, timeout_seconds=20
    )
    assert blocked["status"] == "succeeded", blocked
    assert target.read_bytes() == b"applied"
    assert len(probe.requests) == 3
    assert "occupied by another development" in json.dumps(probe.requests[-1]["messages"])
    blocked_operations = (await client.get(f"/api/v1/runs/{second['id']}/operations")).json()[
        "items"
    ]
    assert len(blocked_operations) == 1 and blocked_operations[0]["status"] == "not_started"
    assert (await client.get(f"/api/v1/operations/{operations[0]['id']}")).json()[
        "status"
    ] == "unknown"


async def test_external_write_grant_is_exact_and_revocable(external_writer):
    app, client, _, session, target, reads = external_writer
    arguments = {
        "path": str(target),
        "content": "original content",
        "expected_digest": content_digest(b"original content"),
    }
    first = await write_turn(external_writer, arguments, key="grant-first")
    assert first["status"] == "waiting_approval", first
    allowed = await decision(client, first, scope="session")
    await wait_status(client, first["id"], {"succeeded"})
    second = await write_turn(external_writer, arguments, key="grant-second")
    assert second["status"] == "succeeded", second
    read_count = len(reads)
    await app.state.grants.revoke(allowed["grant_id"], 1)
    third = await write_turn(external_writer, arguments, key="grant-third")
    assert third["status"] == "waiting_approval", third
    assert len(reads) == read_count
    await decision(client, third, action="reject", key="reject-third")
    await wait_status(client, third["id"], {"succeeded"})


async def test_external_write_approval_edit_changes_only_the_new_target(external_writer):
    _, client, _, _, target, reads = external_writer
    first = await write_turn(
        external_writer,
        {
            "path": str(target),
            "content": "first",
            "expected_digest": content_digest(b"original content"),
        },
    )
    assert first["status"] == "waiting_approval", first
    other = target.parent / "edited.txt"
    await decision(
        client,
        first,
        action="edit",
        edited_args={"path": str(other), "content": "approved edit"},
        key="edit",
    )
    async with asyncio.timeout(10):
        while True:
            current = (await client.get(f"/api/v1/runs/{first['id']}")).json()
            if (
                current["status"] == "waiting_approval"
                and current["pending_approval_ids"]
                and current["pending_approval_ids"] != first["pending_approval_ids"]
            ):
                break
            await asyncio.sleep(0.02)
    assert reads == [] and not other.exists()
    await decision(client, current, key="approve-edited")
    final = await wait_status(client, first["id"], {"succeeded", "failed", "recovery_required"})
    assert final["status"] == "succeeded", final
    assert other.read_text() == "approved edit"
    assert target.read_bytes() == b"original content"


@pytest.mark.parametrize("sensitive", [False, True])
async def test_external_full_automatic_scope_keeps_credentials_under_review(
    external_writer, sensitive
):
    app, client, _, session, target, _ = external_writer
    assert (
        await patch(client, f"/api/v1/sessions/{session}", {"permission_level": "full"}, "full")
    ).status_code == 200
    destination = target.parent / (".env" if sensitive else "automatic.txt")
    run = await write_turn(external_writer, {"path": str(destination), "content": "example"})
    if sensitive:
        assert run["status"] == "waiting_approval", run
        approval = (await client.get(f"/api/v1/approvals/{run['pending_approval_ids'][0]}")).json()
        assert approval["high_risk"] and approval["allowed_grant_scopes"] == ["none"]
        assert not destination.exists()
        await decision(client, run)
        await wait_status(client, run["id"], {"succeeded"})
    else:
        assert run["status"] == "succeeded", run
    assert destination.read_text() == "example"


async def test_confirmed_external_receipt_does_not_overwrite_later_edits_on_resume(
    external_writer, monkeypatch
):
    from zeekagent.adapters.engines.langgraph.agent.internal.application.run_continuations import (
        RunContinuationService,
    )
    from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
        OperationService,
    )
    from zeekagent.domain.run_resume import RunResume

    app, client, probe, _, target, _ = external_writer
    target = target.parent / "new-parent/new.txt"
    original = OperationService.record_result
    failed = False

    async def lose_confirmed_reply(self, lease, status, result):
        nonlocal failed
        value = await original(self, lease, status, result)
        if (
            not failed
            and lease.operation.normalized_action.get("kind") == "external_file"
            and status == "succeeded"
        ):
            failed = True
            raise OSError("The committed receipt reply was lost.")
        return value

    monkeypatch.setattr(OperationService, "record_result", lose_confirmed_reply)
    run = await write_turn(external_writer, {"path": str(target), "content": "first"})
    assert run["status"] == "waiting_approval", run
    await decision(client, run)
    stopped = await wait_status(client, run["id"], {"recovery_required", "succeeded", "failed"})
    assert stopped["status"] == "recovery_required", stopped
    target.write_text("later user change")
    await RunContinuationService(app.state.runs, app.state.connections.saver).resume(
        run["id"],
        RunResume(
            expected_version=stopped["version"],
            expected_generation=stopped["generation"],
            action="continue",
            checkpoint_ref=stopped["checkpoint_ref"],
        ),
        stopped["version"],
        "receipt-resume",
    )
    final = await wait_status(client, run["id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded", final
    assert target.read_text() == "later user change"
    assert len(probe.requests) == 2


async def test_external_writes_from_two_sessions_serialize_and_check_content(
    external_writer, monkeypatch
):
    app, client, probe, session, target, _ = external_writer
    assert (
        await patch(client, f"/api/v1/sessions/{session}", {"permission_level": "full"}, "full")
    ).status_code == 200
    response = await writer_session(
        client,
        target.parent.with_name(target.parent.name + "-concurrent-workspace"),
        "concurrent-writer",
        permission="full",
    )
    assert response.status_code == 201, response.text
    entered, release = threading.Event(), threading.Event()
    original = FileWrites.apply
    effects = []

    def held_effect(self, prepared, control):
        effects.append(prepared.path)
        entered.set()
        assert release.wait(10)
        original(self, prepared, control)

    monkeypatch.setattr(FileWrites, "apply", held_effect)
    arguments = {
        "path": str(target),
        "content": "first",
        "expected_digest": content_digest(b"original content"),
    }
    probe.outputs.append(tool_stream([("write_file", arguments)]))
    first = await create_turn(client, session, "concurrent-first")
    assert first.status_code == 202
    try:
        assert await asyncio.to_thread(entered.wait, 10)
        probe.outputs.append(tool_stream([("write_file", {**arguments, "content": "second"})]))
        second = await create_turn(client, response.json()["id"], "concurrent-second")
        assert second.status_code == 202
        async with asyncio.timeout(10):
            while len(probe.requests) < 2:  # noqa: ASYNC110 - bounded transport observation
                await asyncio.sleep(0.02)
    finally:
        release.set()
    one = await wait_status(client, first.json()["run_id"], {"succeeded", "failed"})
    two = await wait_status(client, second.json()["run_id"], {"succeeded", "failed"})
    assert one["status"] == two["status"] == "succeeded"
    assert target.read_bytes() == b"first"
    assert effects == [target.name]
    operations = (await client.get(f"/api/v1/runs/{two['id']}/operations")).json()["items"]
    assert len(operations) == 1 and operations[0]["status"] == "not_started"


async def test_main_without_workspace_does_not_offer_unusable_write_tools(external_writer):
    _, client, probe, _, target, reads = external_writer
    response = await seed_session(
        client,
        headers={"Idempotency-Key": "without-workspace"},
        json={
            "workspace_id": None,
            "execution_mode": "trusted_local",
            "permission_level": "workspace_full",
        },
    )
    assert response.status_code == 201, response.text
    default = (*external_writer[:3], response.json()["id"], *external_writer[4:])
    run = await write_turn(
        default,
        {
            "path": str(target),
            "content": "forbidden",
            "expected_digest": content_digest(b"original content"),
        },
    )
    assert run["status"] == "succeeded", run
    names = {tool["function"]["name"] for tool in probe.requests[0]["tools"]}
    assert not names.intersection({"write_file", "edit_file", "delete_file"})
    assert target.read_bytes() == b"original content" and reads == []
    assert run["pending_approval_ids"] == []
    operations = (await client.get(f"/api/v1/runs/{run['id']}/operations")).json()["items"]
    assert operations == []
    feedback = [
        item["content"] for item in probe.requests[-1]["messages"] if item["role"] == "tool"
    ]
    assert any("Task-scoped writes require a registered workspace" in value for value in feedback)
