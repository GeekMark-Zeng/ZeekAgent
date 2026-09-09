"""Git jobs bind repository identity and heads and never replay uncertain remote effects."""

import asyncio
import shutil
import subprocess

import pytest

from tests.api.contracts import assert_design_schema
from tests.api.test_installations import finished
from tests.api.test_run_execution import running_service as running_service


def git(root, *args):
    executable = shutil.which("git")
    if executable is None:
        pytest.skip("Git is required")
    return (
        subprocess.run([executable, "-C", str(root), *args], check=True, capture_output=True)
        .stdout.decode()
        .strip()
    )


@pytest.fixture
async def repository(running_service, tmp_path):
    app, client, _, _ = running_service
    root = tmp_path / "repository"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.invalid")
    (root / "tracked.txt").write_text("Initial\n", encoding="utf-8")
    git(root, "add", "tracked.txt")
    git(root, "commit", "-m", "Initial")
    response = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(root)},
        headers={"Idempotency-Key": "workspace"},
    )
    assert response.status_code == 201, response.text
    return app, client, root, response.json()["id"]


async def request_git(
    client, workspace, action, target=None, branch="main", head=None, key="git", **values
):
    return await client.post(
        f"/api/v1/workspaces/{workspace}/git-operations",
        json={
            "action": action,
            "target": target or workspace,
            "branch": branch,
            "expected_head": head,
            **values,
        },
        headers={"Idempotency-Key": key},
    )


async def test_workspace_commit_uses_frozen_staged_contents_and_preserves_other_files(repository):
    _, client, root, workspace = repository
    original = git(root, "rev-parse", "HEAD")
    (root / "tracked.txt").write_text("Staged change\n", encoding="utf-8")
    (root / "untracked.txt").write_text("Unselected\n", encoding="utf-8")
    git(root, "add", "tracked.txt")
    accepted = await request_git(
        client, workspace, "commit", head=original, message="Reviewed commit"
    )
    assert accepted.status_code == 202, accepted.text
    assert (
        await request_git(client, workspace, "commit", head=original, message="Reviewed commit")
    ).json() == accepted.json()
    job = await finished(client, accepted.json()["job_id"])
    assert job["status"] == "succeeded", job
    assert_design_schema("GitJobResult", job["result"])
    assert git(root, "log", "-1", "--format=%s") == "Reviewed commit"
    assert git(root, "show", "HEAD:tracked.txt") == "Staged change"
    assert git(root, "status", "--porcelain") == "?? untracked.txt"
    assert job["result"]["head"] != original


async def test_push_and_fast_forward_pull_use_the_explicit_remote(repository, tmp_path):
    _, client, root, workspace = repository
    remote = tmp_path / "remote.git"
    remote.mkdir()
    git(remote, "init", "--bare")
    git(remote, "symbolic-ref", "HEAD", "refs/heads/main")
    git(root, "remote", "add", "origin", str(remote))
    head = git(root, "rev-parse", "HEAD")
    accepted = await request_git(client, workspace, "push", head=head, remote="origin", key="push")
    assert accepted.status_code == 202, accepted.text
    pushed = await finished(client, accepted.json()["job_id"])
    assert pushed["status"] == "succeeded", pushed
    assert git(remote, "rev-parse", "refs/heads/main") == head
    writer = tmp_path / "writer"
    git(tmp_path, "clone", str(remote), str(writer))
    git(writer, "config", "user.name", "Test")
    git(writer, "config", "user.email", "test@example.invalid")
    (writer / "tracked.txt").write_text("Remote change\n", encoding="utf-8")
    git(writer, "commit", "-am", "Remote update")
    git(writer, "push", "origin", "main")
    accepted = await request_git(client, workspace, "pull", head=head, remote="origin", key="pull")
    assert accepted.status_code == 202, accepted.text
    pulled = await finished(client, accepted.json()["job_id"])
    assert pulled["status"] == "succeeded", pulled
    assert (root / "tracked.txt").read_text(encoding="utf-8") == "Remote change\n"
    assert git(root, "rev-parse", "HEAD") == git(remote, "rev-parse", "refs/heads/main")


async def test_stale_head_is_rejected_before_a_git_job_is_admitted(repository):
    _, client, root, workspace = repository
    head = git(root, "rev-parse", "HEAD")
    response = await request_git(client, workspace, "commit", head="0" * 40, message="Stale")
    assert response.status_code == 412, response.text
    assert git(root, "rev-parse", "HEAD") == head


async def test_uncertain_push_requires_operation_reconciliation_before_job_resume(
    repository, tmp_path, monkeypatch
):
    import zeekagent.application.git_operations as implementation

    _, client, root, workspace = repository
    remote = tmp_path / "uncertain.git"
    remote.mkdir()
    git(remote, "init", "--bare")
    git(root, "remote", "add", "origin", str(remote))
    original = implementation.execute_git
    calls = []

    async def uncertain(target, args, **kwargs):
        output = await original(target, args, **kwargs)
        if args[0] == "push":
            calls.append(args)
            raise OSError("Receipt was lost after remote acceptance")
        return output

    monkeypatch.setattr(implementation, "execute_git", uncertain)
    head = git(root, "rev-parse", "HEAD")
    accepted = await request_git(client, workspace, "push", head=head, remote="origin")
    assert accepted.status_code == 202, accepted.text
    job = await finished(client, accepted.json()["job_id"])
    assert job["status"] == "recovery_required", job
    assert git(remote, "rev-parse", "refs/heads/main") == head
    response = await client.post(
        f"/api/v1/jobs/{job['id']}/resume",
        json={"expected_version": job["version"]},
        headers={"If-Match": f'"{job["version"]}"', "Idempotency-Key": "resume"},
    )
    assert response.status_code == 409, response.text
    assert len(calls) == 1
    from tests.api.test_operations import evidence

    operation = (await client.get(f"/api/v1/jobs/{job['id']}/operations")).json()["items"][0]
    artifact = await evidence(client)
    resolved = await client.post(
        f"/api/v1/operations/{operation['id']}/resolutions",
        headers={"If-Match": f'"{operation["version"]}"', "Idempotency-Key": "resolve-git"},
        json={
            "expected_version": operation["version"],
            "action_digest": operation["action_digest"],
            "outcome": "confirmed_succeeded",
            "note": "The remote branch was independently checked against the requested commit.",
            "evidence_artifact_ids": [artifact["id"]],
            "result": {
                "kind": "git",
                "operation_id": operation["id"],
                "head": head,
                "branch": "main",
                "diagnostics": [],
            },
        },
    )
    assert resolved.status_code == 200, resolved.text
    response = await client.post(
        f"/api/v1/jobs/{job['id']}/resume",
        json={"expected_version": job["version"]},
        headers={"If-Match": f'"{job["version"]}"', "Idempotency-Key": "confirmed-resume"},
    )
    assert response.status_code == 202, response.text
    assert (await finished(client, job["id"]))["status"] == "succeeded"
    assert len(calls) == 1


async def test_copy_commit_includes_eligible_changes_without_deleting_excluded_tracked_files(
    repository,
):
    from pathlib import Path

    _, client, root, workspace = repository
    (root / ".env").write_text("ORIGINAL_SECRET\n", encoding="utf-8")
    git(root, "add", "-f", ".env")
    git(root, "commit", "-m", "Tracked excluded fixture")
    head = git(root, "rev-parse", "HEAD")
    session = await client.post(
        "/api/v1/sessions",
        json={"workspace_id": workspace, "execution_mode": "trusted_local"},
        headers={"Idempotency-Key": "copy-session"},
    )
    assert session.status_code == 201, session.text
    copy_id = session.json()["working_copy_id"]
    async with asyncio.timeout(15):
        while True:
            copy = (await client.get("/api/v1/working-copies/" + copy_id)).json()
            if copy["status"] in {"ready", "failed"}:
                break
            await asyncio.sleep(0.01)
    assert copy["status"] == "ready", copy
    target = Path(copy["root_path"])
    (target / "tracked.txt").write_text("Copy change\n", encoding="utf-8")
    (target / "new.txt").write_text("New eligible file\n", encoding="utf-8")
    (target / ".env").write_text("UNSELECTED_SECRET\n", encoding="utf-8")
    accepted = await request_git(
        client,
        workspace,
        "commit",
        target=copy_id,
        branch="HEAD",
        head=head,
        message="Commit copy changes",
    )
    assert accepted.status_code == 202, accepted.text
    job = await finished(client, accepted.json()["job_id"])
    assert job["status"] == "succeeded", job
    assert git(target, "show", "HEAD:new.txt") == "New eligible file"
    assert git(target, "show", "HEAD:.env") == "ORIGINAL_SECRET"
    assert git(root, "rev-parse", "HEAD") == head
    assert git(target, "diff", "--cached", "--name-only") == ""


async def test_initial_commit_requires_selected_contents(running_service, tmp_path):
    _, client, _, _ = running_service
    root = tmp_path / "empty-repository"
    root.mkdir()
    git(root, "init", "-b", "main")
    git(root, "config", "user.name", "Test")
    git(root, "config", "user.email", "test@example.invalid")
    workspace = await client.post(
        "/api/v1/workspaces",
        json={"root_path": str(root)},
        headers={"Idempotency-Key": "empty-workspace"},
    )
    accepted = await request_git(
        client, workspace.json()["id"], "commit", head="unborn", message="Empty"
    )
    assert accepted.status_code == 202, accepted.text
    job = await finished(client, accepted.json()["job_id"])
    assert job["status"] == "failed", job
    assert git(root, "for-each-ref") == ""


@pytest.mark.parametrize("decision", ["approve", "reject"])
async def test_force_push_main_requires_a_fresh_durable_decision(repository, tmp_path, decision):
    from tests.api.test_approvals import decide

    app, client, root, workspace = repository
    remote = tmp_path / "reviewed.git"
    remote.mkdir()
    git(remote, "init", "--bare")
    git(root, "remote", "add", "origin", str(remote))
    head = git(root, "rev-parse", "HEAD")
    accepted = await request_git(client, workspace, "push", head=head, remote="origin", force=True)
    assert accepted.status_code == 202, accepted.text
    async with asyncio.timeout(15):
        while True:
            job = (await client.get("/api/v1/jobs/" + accepted.json()["job_id"])).json()
            if job["status"] not in {"queued", "running"}:
                break
            await asyncio.sleep(0.01)
    assert job["status"] == "waiting_approval", job
    assert git(remote, "for-each-ref") == ""
    approval = await app.state.approvals.get(job["approval_ids"][0])
    assert approval.high_risk is True
    response = await decide(client, approval, decision=decision)
    assert response.status_code == 200, response.text
    done = await finished(client, job["id"])
    assert done["status"] == ("succeeded" if decision == "approve" else "failed"), done
    if decision == "approve":
        assert git(remote, "rev-parse", "refs/heads/main") == head
    else:
        assert git(remote, "for-each-ref") == ""


async def test_dirty_pull_releases_reservation_without_dispatching_an_effect(repository, tmp_path):
    _, client, root, workspace = repository
    remote = tmp_path / "clean.git"
    git(tmp_path, "clone", "--bare", str(root), str(remote))
    git(root, "remote", "add", "origin", str(remote))
    head = git(root, "rev-parse", "HEAD")
    (root / "tracked.txt").write_text("Local edit\n", encoding="utf-8")
    accepted = await request_git(client, workspace, "pull", head=head, remote="origin")
    assert accepted.status_code == 202, accepted.text
    job = await finished(client, accepted.json()["job_id"])
    assert job["status"] == "failed", job
    operations = (await client.get(f"/api/v1/jobs/{job['id']}/operations")).json()["items"]
    assert operations[0]["status"] == "not_started"
    assert (root / "tracked.txt").read_text(encoding="utf-8") == "Local edit\n"
    git(root, "add", "tracked.txt")
    retry = await request_git(client, workspace, "commit", head=head, message="Local", key="commit")
    assert retry.status_code == 202, retry.text
    assert (await finished(client, retry.json()["job_id"]))["status"] == "succeeded"
