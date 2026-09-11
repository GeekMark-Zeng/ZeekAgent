"""Reviewed file receipts are validated before making an unknown effect final."""

import copy

import pytest

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_artifacts import upload
from tests.api.test_changesets import finish_job, prepare_project, proposal, review, submit_apply
from tests.api.test_operation_receipts import resolve_receipt
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.jobs import JobResume


@pytest.fixture
async def uncertain_apply(app, client, tmp_path, monkeypatch, request):
    import zeekagent.application.change_apply as module

    root, directory, working_copy = await prepare_project(app, client, tmp_path)
    kind = request.node.callspec.params["kind"]
    if kind == "delete":
        (directory / "a").unlink()
    elif kind == "rename":
        (directory / "a").rename(directory / "renamed")
    else:
        (directory / "a").write_bytes(b"new-a" if kind == "write" else b"\x00\xffnew")
    resource, files = await proposal(app, client, working_copy.id)
    assert len(files) == 1
    resource = await review(client, resource)
    assert (await submit_apply(client, resource, files)).status_code == 202
    apply = module.apply_item
    calls = []

    def lose_receipt(*args, **kwargs):
        calls.append(args[2].id)
        apply(*args, **kwargs)
        raise OSError("The file effect completed but its receipt was lost.")

    monkeypatch.setattr(module, "apply_item", lose_receipt)
    lease = await app.state.jobs.claim_next({"apply"})
    with pytest.raises(ServiceError, match="reconcile"):
        await app.state.change_apply.execute(lease)
    job = await app.state.jobs.finish(lease, "recovery_required")
    operation = (await client.get(f"/api/v1/jobs/{job.id}/operations")).json()["items"][0]
    assert operation["status"] == "unknown"
    artifact = (await upload(client, data=b"Inspected all paths", purpose="evidence")).json()
    good = {"file_id": files[0]["id"], "status": "applied", "after_state": files[0]["after_state"]}
    return root, job, operation, artifact, good, calls


@pytest.mark.parametrize("kind", ["write", "delete", "rename", "binary"])
@pytest.mark.parametrize("invalid", ["missing", "identity", "state"])
async def test_invalid_apply_receipt_is_correctable_and_success_does_not_repeat_file_effect(
    app, client, uncertain_apply, kind, invalid
):
    root, job, operation, artifact, good, calls = uncertain_apply
    bad = copy.deepcopy(good)
    if invalid == "missing":
        bad = None
    elif invalid == "identity":
        bad["file_id"] = "another-file"
    else:
        bad["after_state"] = None if good["after_state"] else {"kind": "directory"}
    rejected = await resolve_receipt(client, operation, artifact, bad)
    assert rejected.status_code == 422, rejected.text
    assert (await client.get(f"/api/v1/operations/{operation['id']}")).json() == operation
    accepted = await resolve_receipt(client, operation, artifact, good)
    assert accepted.status_code == 200, accepted.text
    assert (await resolve_receipt(client, operation, artifact, good)).json() == accepted.json()
    path = root / operation["target"]["path"]
    path.write_bytes(b"later user edit")
    await app.state.jobs.resume(
        job.id, JobResume(expected_version=job.version), job.version, "resume"
    )
    result = await finish_job(app, "apply")
    assert result.status == "applied"
    assert path.read_bytes() == b"later user edit"
    assert calls == [good["file_id"]]


@pytest.mark.parametrize("kind", ["write"])
async def test_apply_receipt_preserves_json_boolean_types(client, uncertain_apply, kind):
    _, _, operation, artifact, good, _ = uncertain_apply
    bad = copy.deepcopy(good)
    assert bad["after_state"]["executable"] is False
    bad["after_state"]["executable"] = 0
    rejected = await resolve_receipt(client, operation, artifact, bad)
    assert rejected.status_code == 422, rejected.text
    assert (await client.get(f"/api/v1/operations/{operation['id']}")).json() == operation
