"""Unknown file effects require explicit evidence and never get blindly repeated."""

import pytest

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_artifacts import upload
from tests.api.test_changesets import finish_job, prepare_project, proposal, review, submit_apply
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.jobs import JobResume


@pytest.mark.parametrize("applied_before_failure", [False, True])
async def test_reconciled_effect_is_reused_or_dispatched_only_when_confirmed_not_executed(
    app, client, tmp_path, monkeypatch, applied_before_failure
):
    import zeekagent.application.change_apply as module

    root, directory, copy = await prepare_project(app, client, tmp_path)
    (directory / "a").write_bytes(b"new-a")
    resource, files = await proposal(app, client, copy.id)
    resource = await review(client, resource)
    assert (await submit_apply(client, resource, files)).status_code == 202
    original = module.apply_item
    calls = 0

    def fail(*args, **kwargs):
        nonlocal calls
        calls += 1
        if applied_before_failure:
            original(*args, **kwargs)
        raise OSError("Simulated loss of the effect result.")

    monkeypatch.setattr(module, "apply_item", fail)
    lease = await app.state.jobs.claim_next({"apply"})
    with pytest.raises(ServiceError) as failure:
        await app.state.change_apply.execute(lease)
    assert failure.value.code == "operation_result_unknown"
    paused = await app.state.jobs.finish(lease, "recovery_required")
    with pytest.raises(ServiceError):
        await app.state.jobs.resume(
            paused.id, JobResume(expected_version=paused.version), paused.version, "early"
        )
    operations = (await client.get(f"/api/v1/jobs/{paused.id}/operations")).json()["items"]
    operation = operations[0]
    assert operation["status"] == "unknown"
    evidence = (
        await upload(
            client, data=b"Observed both target paths.", media="text/plain", purpose="evidence"
        )
    ).json()
    receipt = {
        "file_id": files[0]["id"],
        "status": "applied",
        "after_state": files[0]["after_state"],
    }
    resolved = await client.post(
        f"/api/v1/operations/{operation['id']}/resolutions",
        json={
            "expected_version": operation["version"],
            "action_digest": operation["action_digest"],
            "outcome": "confirmed_succeeded"
            if applied_before_failure
            else "confirmed_not_executed",
            "evidence_artifact_ids": [evidence["id"]],
            "result": receipt if applied_before_failure else None,
            "note": "Both paths were inspected.",
        },
        headers={"If-Match": f'"{operation["version"]}"', "Idempotency-Key": "resolve"},
    )
    assert resolved.status_code == 200, resolved.text
    monkeypatch.setattr(module, "apply_item", original)
    await app.state.jobs.resume(
        paused.id, JobResume(expected_version=paused.version), paused.version, "resume"
    )
    result = await finish_job(app, "apply")
    assert result.status == "applied"
    assert calls == 1
    assert (root / "a").read_bytes() == b"new-a"
    assert (await client.get(f"/api/v1/jobs/{paused.id}/operations")).json()["items"][0][
        "id"
    ] == operation["id"]


async def test_interruption_after_baseline_advance_reuses_receipts_without_overwriting_later_edits(
    app, client, tmp_path
):
    root, directory, copy = await prepare_project(app, client, tmp_path)
    (directory / "a").write_bytes(b"applied")
    resource, files = await proposal(app, client, copy.id)
    resource = await review(client, resource)
    assert (await submit_apply(client, resource, files)).status_code == 202
    lease = await app.state.jobs.claim_next({"apply"})
    await app.state.change_apply.execute(lease)
    (root / "a").write_bytes(b"later user edit")
    await app.state.jobs.recover_interrupted()
    job = await app.state.jobs.get(lease.job.id)
    await app.state.jobs.resume(
        job.id, JobResume(expected_version=job.version), job.version, "resume"
    )
    assert (await finish_job(app, "apply")).status == "applied"
    assert (root / "a").read_bytes() == b"later user edit"


async def test_abandon_reconciled_apply_keeps_successful_baseline_and_releases_workspace(
    app, client, tmp_path, monkeypatch
):
    import zeekagent.application.change_apply as module

    root, directory, copy = await prepare_project(app, client, tmp_path)
    (directory / "a").write_bytes(b"new-a")
    (directory / "b").write_bytes(b"new-b")
    resource, files = await proposal(app, client, copy.id)
    resource = await review(client, resource)
    assert (await submit_apply(client, resource, files)).status_code == 202
    original = module.apply_item

    def fail(root, identity, item, store, control):
        if item.path == "b":
            raise OSError("The remaining operation result was lost.")
        return original(root, identity, item, store, control)

    monkeypatch.setattr(module, "apply_item", fail)
    lease = await app.state.jobs.claim_next({"apply"})
    with pytest.raises(ServiceError):
        await app.state.change_apply.execute(lease)
    job = await app.state.jobs.finish(lease, "recovery_required")
    current = await app.state.changesets.get(resource["id"])
    url = f"/api/v1/changesets/{resource['id']}/abandon"
    body = {"expected_version": current.version, "changeset_digest": current.digest}
    headers = {"If-Match": f'"{current.version}"', "Idempotency-Key": "abandon"}
    assert (await client.post(url, json=body, headers=headers)).status_code == 409
    operations = (await client.get(f"/api/v1/jobs/{job.id}/operations")).json()["items"]
    unknown = next(value for value in operations if value["status"] == "unknown")
    evidence = (
        await upload(
            client,
            data=b"The remaining file was inspected.",
            media="text/plain",
            purpose="evidence",
        )
    ).json()
    resolved = await client.post(
        f"/api/v1/operations/{unknown['id']}/resolutions",
        json={
            "expected_version": unknown["version"],
            "action_digest": unknown["action_digest"],
            "outcome": "abort",
            "evidence_artifact_ids": [evidence["id"]],
            "result": None,
            "note": "Do not retry the remaining item.",
        },
        headers={"If-Match": f'"{unknown["version"]}"', "Idempotency-Key": "abort-effect"},
    )
    assert resolved.status_code == 200
    accepted = await client.post(url, json=body, headers=headers)
    assert accepted.status_code == 202, accepted.text
    assert (await client.post(url, json=body, headers=headers)).json() == accepted.json()
    assert (await app.state.jobs.get(job.id)).status == "cancelled"
    assert (await finish_job(app, "apply")).status == "partially_applied"
    assert (root / "a").read_bytes() == b"new-a"
    assert (root / "b").read_bytes() == b"old-b"
    _, remaining = await proposal(app, client, copy.id, "after-abandon")
    assert [item["path"] for item in remaining] == ["b"]


async def test_cancellation_while_saving_receipt_marks_the_completed_effect_unknown(
    app, client, tmp_path, monkeypatch
):
    import asyncio

    _, directory, copy = await prepare_project(app, client, tmp_path)
    (directory / "a").write_bytes(b"changed")
    resource, files = await proposal(app, client, copy.id)
    resource = await review(client, resource)
    assert (await submit_apply(client, resource, files)).status_code == 202
    started = asyncio.Event()
    original = app.state.operations.record_result

    async def record(lease, status, result):
        if status == "succeeded":
            started.set()
            await asyncio.Event().wait()
        return await original(lease, status, result)

    monkeypatch.setattr(app.state.operations, "record_result", record)
    lease = await app.state.jobs.claim_next({"apply"})
    task = asyncio.create_task(app.state.change_apply.execute(lease))
    await asyncio.wait_for(started.wait(), 5)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    operations = (await client.get(f"/api/v1/jobs/{lease.job.id}/operations")).json()["items"]
    assert operations[0]["status"] == "unknown"
