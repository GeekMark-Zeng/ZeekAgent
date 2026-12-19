"""Immutable direct-workspace change captures."""

from tests.api.contracts import assert_design_schema


async def finish_job(app, kind):
    assert kind == "changeset"
    lease = await app.state.jobs.claim_next({kind})
    assert lease is not None
    result = await app.state.changesets.execute(lease)
    job = await app.state.jobs.finish(lease, "succeeded", result=result)
    assert_design_schema("Job", job.model_dump(mode="json"))
    return result


async def proposal(app, client, copy_id, key="proposal", *, refresh=False):
    copy = await app.state.working_copies.get(copy_id)
    response = await client.post(
        f"/api/v1/working-copies/{copy_id}/changesets",
        json={"refresh_target_base": True} if refresh else {},
        headers={"If-Match": f'"{copy.version}"', "Idempotency-Key": key},
    )
    assert response.status_code == 202, response.text
    result = await finish_job(app, "changeset")
    resource = (await client.get(f"/api/v1/changesets/{result.changeset_id}")).json()
    files = (await client.get(f"/api/v1/changesets/{result.changeset_id}/files")).json()["items"]
    assert_design_schema("ChangeSet", resource)
    for item in files:
        assert_design_schema("ChangeFile", item)
    return resource, files


async def prepare_project(app, client, tmp_path, files=None):
    from pathlib import Path

    from tests.api.test_working_copies import create_session, finish_copy

    root = tmp_path / "project"
    root.mkdir()
    for path, data in (files or {"a": b"old-a", "b": b"old-b"}).items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
    response, _ = await create_session(client, root)
    await finish_copy(app)
    copy = await app.state.working_copies.get(response.json()["working_copy_id"])
    assert Path(copy.root_path) == root.resolve()
    return root, root, copy
