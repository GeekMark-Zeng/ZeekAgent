"""External content requires real permission ceilings and durable scoped approval."""

import asyncio
import json
from pathlib import Path

import pytest

from tests.api.test_permission_settings import patch
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service
from tests.api.test_working_copies import create_session
from tests.runtime.test_file_tools import tool_stream
from tests.session_seeds import seed_session
from zeekagent.integrations.file_reads import ReadOnlyFiles


@pytest.fixture
async def external(running_service, tmp_path_factory, monkeypatch):
    app, client, probe, _ = running_service
    folder = tmp_path_factory.mktemp("external-files")
    target = folder / "document.txt"
    target.write_text("EXTERNAL_PRIVATE_TEXT\nSecond line\n", encoding="utf-8")
    response = await client.post(
        "/api/v1/agents",
        headers={"Idempotency-Key": "reader"},
        json={
            "write_scope": {"scope": "user"},
            "definition": {
                "name": "external-reader",
                "type": "main",
                "description": "Read explicitly authorized filesystem paths.",
                "permission": "full",
                "system_prompt": "Read the requested file.",
                "tools": ["read_file", "list_directory", "search_files", "search_content"],
            },
        },
    )
    assert response.status_code == 201, response.text
    response = await seed_session(
        client,
        headers={"Idempotency-Key": "external-session"},
        json={
            "workspace_id": None,
            "execution_mode": "trusted_local",
            "mode": "user:external-reader",
            "permission_level": "workspace_full",
        },
    )
    assert response.status_code == 201, response.text
    reads = []
    original = ReadOnlyFiles.bytes

    def observed(files, path, control):
        if files.root == folder:
            reads.append(path)
        return original(files, path, control)

    monkeypatch.setattr(ReadOnlyFiles, "bytes", observed)
    return app, client, probe, response.json()["id"], target, reads


async def read_turn(external, key, *, name="read_file", arguments=None):
    _, client, probe, session, target, _ = external
    probe.outputs.append(tool_stream([(name, arguments or {"path": str(target)})]))
    response = await create_turn(client, session, key)
    assert response.status_code == 202, response.text
    return await wait_status(
        client, response.json()["run_id"], {"waiting_approval", "succeeded", "failed"}
    )


async def decision(
    client, run, *, action="approve", scope="none", key="decision", edited_args=None
):
    approval = (await client.get(f"/api/v1/approvals/{run['pending_approval_ids'][0]}")).json()
    body = {
        "expected_version": approval["request_version"],
        "action_digest": approval["action_digest"],
        "decision": action,
        "grant_scope": scope,
    }
    if edited_args is not None:
        body["edited_args"] = edited_args
    response = await client.post(
        f"/api/v1/approvals/{approval['id']}/decisions",
        json=body,
        headers={"If-Match": f'"{approval["version"]}"', "Idempotency-Key": key},
    )
    assert response.status_code == 200, response.text
    return response.json()


@pytest.mark.parametrize("action", ["approve", "reject"])
async def test_external_file_content_is_not_opened_before_approval(external, action):
    _, client, probe, _, target, reads = external
    run = await read_turn(external, "read")
    assert run["status"] == "waiting_approval", run
    assert reads == []
    assert "EXTERNAL_PRIVATE_TEXT" not in json.dumps(probe.requests)
    approval = (await client.get(f"/api/v1/approvals/{run['pending_approval_ids'][0]}")).json()
    assert not approval["high_risk"]
    operation = (await client.get(f"/api/v1/operations/{approval['operation_id']}")).json()
    assert operation["target"]["path"] == str(target.resolve())
    await decision(client, run, action=action)
    final = await wait_status(client, run["id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded", final
    assert ("EXTERNAL_PRIVATE_TEXT" in json.dumps(probe.requests[-1])) is (action == "approve")
    assert bool(reads) is (action == "approve")


async def test_exact_read_grant_is_reused_and_revocation_requires_new_approval(external):
    app, client, _, _, _, reads = external
    first = await read_turn(external, "first")
    assert first["status"] == "waiting_approval"
    allowed = await decision(client, first, scope="session")
    await wait_status(client, first["id"], {"succeeded"})
    second = await read_turn(external, "second")
    assert second["status"] == "succeeded", second
    assert len(reads) == 2
    await app.state.grants.revoke(allowed["grant_id"], 1)
    third = await read_turn(external, "third")
    assert third["status"] == "waiting_approval"
    assert len(reads) == 2
    await decision(client, third, action="reject", key="reject-third")
    await wait_status(client, third["id"], {"succeeded"})


async def test_credential_path_requires_one_time_review_even_with_full_automatic_permission(
    external,
):
    _, client, _, session, target, reads = external
    assert (
        await patch(client, f"/api/v1/sessions/{session}", {"permission_level": "full"}, "full")
    ).status_code == 200
    credential = target.with_name(".env")
    credential.write_text("TOKEN=private", encoding="utf-8")
    run = await read_turn(external, "credential", arguments={"path": str(credential)})
    assert run["status"] == "waiting_approval", run
    assert reads == []
    approval = (await client.get(f"/api/v1/approvals/{run['pending_approval_ids'][0]}")).json()
    assert approval["high_risk"] and approval["allowed_grant_scopes"] == ["none"]
    await decision(client, run, action="reject")
    await wait_status(client, run["id"], {"succeeded"})


@pytest.mark.parametrize(
    "name,extra",
    [
        ("list_directory", {}),
        ("search_files", {"pattern": "*.txt"}),
        ("search_content", {"pattern": "PRIVATE_TEXT"}),
    ],
)
async def test_directory_read_tools_use_the_explicit_external_root(external, name, extra):
    _, client, probe, _, target, _ = external
    run = await read_turn(
        external, "directory", name=name, arguments={"path": str(target.parent), **extra}
    )
    assert run["status"] == "waiting_approval", run
    approval = (await client.get(f"/api/v1/approvals/{run['pending_approval_ids'][0]}")).json()
    assert approval["high_risk"] is (name == "search_content")
    await decision(client, run)
    final = await wait_status(client, run["id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded", final
    assert "document.txt" in json.dumps(probe.requests[-1]["messages"])


async def test_session_workspace_permission_cannot_be_overridden_by_an_external_request(external):
    app, client, probe, _, target, reads = external
    response = await seed_session(
        client,
        headers={"Idempotency-Key": "bounded"},
        json={
            "workspace_id": None,
            "execution_mode": "trusted_local",
            "permission_level": "workspace_full",
        },
    )
    assert response.status_code == 201
    bounded = (app, client, probe, response.json()["id"], target, reads)
    run = await read_turn(bounded, "bounded-read")
    assert run["status"] == "waiting_approval", run
    assert reads == []
    assert "EXTERNAL_PRIVATE_TEXT" not in json.dumps(probe.requests)
    approval = (await client.get(f"/api/v1/approvals/{run['pending_approval_ids'][0]}")).json()
    operation = (await client.get(f"/api/v1/operations/{approval['operation_id']}")).json()
    assert operation["target"]["path"] == str(target.resolve())
    await decision(client, run)
    final = await wait_status(client, run["id"], {"succeeded", "failed"})
    assert final["status"] == "succeeded", final
    assert reads == [target.name]
    assert "EXTERNAL_PRIVATE_TEXT" in json.dumps(probe.requests[-1]["messages"])


@pytest.mark.parametrize("path", ["relative.txt", "\\\\server\\share\\document.txt"])
async def test_invalid_or_remote_paths_do_not_request_approval_or_read_content(external, path):
    _, _, probe, _, _, reads = external
    run = await read_turn(external, "invalid", arguments={"path": path})
    assert run["status"] == "succeeded" and not run["pending_approval_ids"]
    assert reads == []
    text = json.dumps(probe.requests[-1]["messages"])
    assert "absolute paths are required" in text or "Network shares" in text


async def test_malformed_read_path_is_a_tool_error_without_failing_the_run(external):
    _, _, probe, _, _, reads = external
    run = await read_turn(external, "malformed", arguments={"path": 7})
    assert run["status"] == "succeeded", run
    assert reads == [] and not run["pending_approval_ids"]
    assert "path" in json.dumps(probe.requests[-1]["messages"]).lower()


async def test_read_approval_edit_rechecks_and_reads_only_the_new_target(external):
    _, client, probe, _, target, reads = external
    replacement = target.with_name("replacement.txt")
    replacement.write_text("REPLACEMENT_CONTENT", encoding="utf-8")
    original = await read_turn(external, "edit")
    assert original["status"] == "waiting_approval"
    await decision(
        client, original, action="edit", edited_args={"path": str(replacement)}, key="edit-target"
    )
    async with asyncio.timeout(8):
        while True:
            current = (await client.get(f"/api/v1/runs/{original['id']}")).json()
            if (
                current["status"] == "waiting_approval"
                and current["pending_approval_ids"]
                and current["pending_approval_ids"] != original["pending_approval_ids"]
            ):
                break
            await asyncio.sleep(0.02)
    assert reads == []
    await decision(client, current, key="approve-new")
    await wait_status(client, original["id"], {"succeeded"})
    assert reads == [replacement.name]
    result = json.dumps(probe.requests[-1]["messages"])
    assert "REPLACEMENT_CONTENT" in result and "EXTERNAL_PRIVATE_TEXT" not in result


async def test_replaced_read_root_invalidates_the_old_approval(external):
    _, client, probe, _, target, reads = external
    run = await read_turn(external, "replaced")
    assert run["status"] == "waiting_approval"
    folder = target.parent.resolve()
    backup = folder.with_name(folder.name + "-backup").resolve()
    assert folder.parent == backup.parent and not backup.exists()
    folder.rename(backup)
    folder.mkdir()
    target.write_text("UNAPPROVED_REPLACEMENT", encoding="utf-8")
    await decision(client, run)
    await wait_status(client, run["id"], {"succeeded"})
    assert reads == []
    assert "UNAPPROVED_REPLACEMENT" not in json.dumps(probe.requests[-1]["messages"])


async def test_workspace_full_reads_sensitive_copy_content_without_extra_confirmation(external):
    app, client, probe, _, target, _ = external
    config_path = app.state.settings.data_dir / "config.yaml"
    document = json.loads(config_path.read_text(encoding="utf-8"))
    document["providers"]["test"]["definition"]["model_profiles"][0]["context_window_tokens"] = (
        16384
        + document["providers"]["test"]["definition"]["model_profiles"][0]["max_output_tokens"]
    )
    config_path.write_text(json.dumps(document), encoding="utf-8")
    response, _ = await create_session(client, target.parent, key="copy")
    session = response.json()
    async with asyncio.timeout(8):
        while True:
            copy = (await client.get(f"/api/v1/working-copies/{session['working_copy_id']}")).json()
            if copy["status"] == "ready":
                break
            await asyncio.sleep(0.02)
    secret = Path(copy["root_path"]) / ".env"
    secret.write_text("INSIDE_COPY_CONTENT", encoding="utf-8")
    probe.outputs.append(tool_stream([("read_file", {"path": str(secret)})]))
    accepted = (await create_turn(client, session["id"], "copy-read")).json()
    final = await wait_status(
        client,
        accepted["run_id"],
        {"succeeded", "failed", "waiting_approval", "paused", "recovery_required"},
    )
    assert final["status"] == "succeeded", final
    assert "INSIDE_COPY_CONTENT" in json.dumps(probe.requests[-1]["messages"])


async def test_full_session_permission_allows_external_reads(external):
    _, client, probe, session, target, reads = external
    assert (
        await patch(client, f"/api/v1/sessions/{session}", {"permission_level": "full"}, "full")
    ).status_code == 200
    run = await read_turn(external, "automatic")
    assert run["status"] == "succeeded" and not run["pending_approval_ids"], run
    assert reads == [target.name]
    assert "EXTERNAL_PRIVATE_TEXT" in json.dumps(probe.requests[-1]["messages"])


async def test_link_rejection_precedes_target_resolution_and_content_access(external, monkeypatch):
    _, _, probe, _, target, reads = external
    original = Path.is_symlink
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == target or original(path))
    run = await read_turn(external, "link")
    assert run["status"] == "succeeded" and not run["pending_approval_ids"]
    assert reads == []
    assert "do not follow links" in json.dumps(probe.requests[-1]["messages"])
