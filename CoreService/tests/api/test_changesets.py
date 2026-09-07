"""Frozen review proposals and exact file effects across capture, review and apply."""

import asyncio
from pathlib import Path

from tests.api.contracts import assert_design_schema
from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_working_copies import create_session, finish_copy


async def prepare_project(app, client, tmp_path, files=None):
    root = tmp_path / "project"
    root.mkdir()
    for path, data in (files or {"a": b"old-a", "b": b"old-b"}).items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(data)
    response, _ = await create_session(client, root)
    await finish_copy(app)
    copy = await app.state.working_copies.get(response.json()["working_copy_id"])
    return root, Path(copy.root_path), copy


async def finish_job(app, kind):
    lease = await app.state.jobs.claim_next({kind})
    assert lease is not None
    service = app.state.changesets if kind == "changeset" else app.state.change_apply
    result = await service.execute(lease)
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


async def review(client, resource, selection=None, decision="accept", key="review"):
    response = await client.post(
        f"/api/v1/changesets/{resource['id']}/decisions",
        json={
            "expected_version": resource["version"],
            "changeset_digest": resource["digest"],
            "decision": decision,
            "selection": selection or {"all": True},
        },
        headers={"If-Match": f'"{resource["version"]}"', "Idempotency-Key": key},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def submit_apply(client, resource, files, key="apply"):
    expected = {}
    for item in files:
        expected[item["old_path"] or item["path"]] = item["before_state"]
        if item["old_path"]:
            expected[item["path"]] = None
    return await client.post(
        f"/api/v1/changesets/{resource['id']}/apply",
        json={
            "expected_version": resource["version"],
            "changeset_digest": resource["digest"],
            "selection": {"file_ids": [item["id"] for item in files]},
            "expected_target_states": expected,
        },
        headers={"If-Match": f'"{resource["version"]}"', "Idempotency-Key": key},
    )


async def test_review_is_frozen_and_reject_only_marks_the_selected_proposal(app, client, tmp_path):
    root, directory, copy = await prepare_project(app, client, tmp_path)
    (directory / "a").write_bytes(b"proposal")
    resource, files = await proposal(app, client, copy.id)
    (directory / "a").write_bytes(b"later edit")
    rejected = await review(client, resource, decision="reject")
    assert rejected["status"] == "rejected"
    assert rejected["digest"] == resource["digest"]
    assert (root / "a").read_bytes() == b"old-a"
    assert (directory / "a").read_bytes() == b"later edit"
    accepted = await review(client, rejected, key="reconsider")
    response = await submit_apply(client, accepted, files)
    assert response.status_code == 202, response.text
    result = await finish_job(app, "apply")
    assert result.status == "applied"
    assert (root / "a").read_bytes() == b"proposal"
    assert (directory / "a").read_bytes() == b"later edit"


async def test_partial_selection_advances_only_successful_paths(app, client, tmp_path):
    root, directory, copy = await prepare_project(app, client, tmp_path)
    (directory / "a").write_bytes(b"new-a")
    (directory / "b").write_bytes(b"new-b")
    resource, files = await proposal(app, client, copy.id)
    resource = await review(client, resource)
    selected = [item for item in files if item["path"] == "a"]
    assert (await submit_apply(client, resource, selected)).status_code == 202
    await finish_job(app, "apply")
    assert (root / "a").read_bytes() == b"new-a"
    assert (root / "b").read_bytes() == b"old-b"
    current = await app.state.working_copies.get(copy.id)
    assert current.initial_snapshot_id == copy.base_snapshot_id
    assert current.base_snapshot_id != copy.base_snapshot_id
    _, remaining = await proposal(app, client, copy.id, "next-proposal")
    assert [item["path"] for item in remaining] == ["b"]


async def test_preexisting_conflict_causes_zero_batch_writes(app, client, tmp_path):
    root, directory, copy = await prepare_project(app, client, tmp_path)
    (directory / "a").write_bytes(b"new-a")
    (directory / "b").write_bytes(b"new-b")
    resource, files = await proposal(app, client, copy.id)
    resource = await review(client, resource)
    (root / "b").write_bytes(b"user edit")
    assert (await submit_apply(client, resource, files)).status_code == 202
    result = await finish_job(app, "apply")
    assert result.status == "conflict"
    assert (root / "a").read_bytes() == b"old-a"
    assert (root / "b").read_bytes() == b"user edit"
    assert (await app.state.working_copies.get(copy.id)).base_snapshot_id == copy.base_snapshot_id


async def test_mid_batch_conflict_stops_remaining_files_and_keeps_successes(
    app, client, tmp_path, monkeypatch
):
    root, directory, copy = await prepare_project(app, client, tmp_path)
    (directory / "a").write_bytes(b"new-a")
    (directory / "b").write_bytes(b"new-b")
    resource, files = await proposal(app, client, copy.id)
    resource = await review(client, resource)
    original = app.state.operations.record_result

    async def record(lease, status, result):
        saved = await original(lease, status, result)
        if status == "succeeded":
            (root / "b").write_bytes(b"user edit")
        return saved

    monkeypatch.setattr(app.state.operations, "record_result", record)
    assert (await submit_apply(client, resource, files)).status_code == 202
    result = await finish_job(app, "apply")
    assert result.status == "partially_applied"
    assert (root / "a").read_bytes() == b"new-a"
    assert (root / "b").read_bytes() == b"user edit"
    _, remaining = await proposal(app, client, copy.id, "next")
    assert [item["path"] for item in remaining] == ["b"]


async def test_rename_checks_both_paths_and_applies_as_one_review_item(app, client, tmp_path):
    root, directory, copy = await prepare_project(app, client, tmp_path)
    (directory / "a").rename(directory / "renamed")
    resource, files = await proposal(app, client, copy.id)
    assert len(files) == 1
    assert (files[0]["kind"], files[0]["old_path"], files[0]["path"]) == ("rename", "a", "renamed")
    resource = await review(client, resource)
    assert (await submit_apply(client, resource, files)).status_code == 202
    assert (await finish_job(app, "apply")).status == "applied"
    assert not await asyncio.to_thread((root / "a").exists)
    assert (root / "renamed").read_bytes() == b"old-a"


async def test_directory_type_replacement_requires_child_changes_and_preserves_unreviewed_content(
    app, client, tmp_path
):
    root, directory, copy = await prepare_project(app, client, tmp_path, {"folder/child": b"old"})
    (directory / "folder/child").unlink()
    (directory / "folder").rmdir()
    (directory / "folder").write_bytes(b"file instead")
    resource, files = await proposal(app, client, copy.id)
    resource = await review(client, resource)
    parent = [item for item in files if item["path"] == "folder"]
    assert (await submit_apply(client, resource, parent)).status_code == 409
    (root / "folder/private").write_bytes(b"unreviewed")
    assert (await submit_apply(client, resource, files, "whole")).status_code == 202
    assert (await finish_job(app, "apply")).status == "conflict"
    assert (root / "folder/child").read_bytes() == b"old"
    assert (root / "folder/private").read_bytes() == b"unreviewed"
