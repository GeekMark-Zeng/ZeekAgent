"""Sessions execute against the registered workspace without a materialized directory."""

import asyncio
from pathlib import Path

import pytest

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client
from tests.api.test_working_copies import create_session, finish_copy
from zeekagent.domain.runs import TurnCreate


async def queue_run(app, session, key):
    return await app.state.runs.create_turn(
        session["id"],
        TurnCreate.model_validate(
            {"input": {"content_blocks": [{"type": "text", "text": "Build"}]}}
        ),
        key,
    )


async def test_new_session_uses_original_workspace_and_creates_no_copy(app, client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "main.py").write_text("before")
    response, _ = await create_session(client, root)
    await finish_copy(app)
    binding = (
        await client.get(f"/api/v1/working-copies/{response.json()['working_copy_id']}")
    ).json()
    assert Path(binding["root_path"]) == root.resolve()
    assert binding["storage_mode"] == "workspace"
    assert not (app.state.settings.data_dir / "workspaces").exists()
    (root / "main.py").write_text("external edit")
    assert (Path(binding["root_path"]) / "main.py").read_text() == "external edit"


async def test_two_sessions_share_the_workspace_without_forking_files(app, client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    first, _ = await create_session(client, root, key="first")
    await finish_copy(app)
    second, _ = await create_session(client, root, key="second")
    await finish_copy(app)
    bindings = [
        await app.state.working_copies.get(item.json()["working_copy_id"])
        for item in (first, second)
    ]
    assert {Path(item.root_path) for item in bindings} == {root.resolve()}
    assert bindings[0].id != bindings[1].id


async def test_shared_workspace_runs_wait_for_the_previous_session(app, client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    first, _ = await create_session(client, root, key="first")
    await finish_copy(app)
    second, _ = await create_session(client, root, key="second")
    await finish_copy(app)
    await queue_run(app, first.json(), "first-turn")
    await queue_run(app, second.json(), "second-turn")
    active = await app.state.runs.claim("worker")
    assert active is not None
    assert await app.state.runs.claim("worker-2") is None
    await app.state.runs.finish(active.id, active.generation, "failed", "test complete")
    next_run = await app.state.runs.claim("worker-2")
    assert next_run is not None and next_run.session_id != active.session_id


async def test_delete_session_keeps_direct_files_and_other_session(app, client, tmp_path):
    from tests.api.test_resource_lifecycle import finish_delete, remove

    root = tmp_path / "project"
    root.mkdir()
    first, _ = await create_session(client, root, key="first")
    await finish_copy(app)
    second, _ = await create_session(client, root, key="second")
    await finish_copy(app)
    binding = await app.state.working_copies.get(first.json()["working_copy_id"])
    (Path(binding.root_path) / "main.py").write_text("generated code")
    await remove(client, first.json()["id"])
    await finish_delete(app)
    assert (root / "main.py").read_text() == "generated code"
    assert (await client.get(f"/api/v1/sessions/{second.json()['id']}")).status_code == 200


async def legacy_session(app, client, root):
    from zeekagent.application.working_copies import WorkingCopyService

    direct = app.state.working_copies
    legacy = WorkingCopyService(direct.database, direct.settings, direct.jobs, direct.artifacts)
    response, _ = await create_session(client, root)
    lease = await app.state.jobs.claim_next({"working_copy"})
    result = await legacy.execute(lease)
    await app.state.jobs.finish(lease, "succeeded", result=result)
    from sqlalchemy import update

    from zeekagent.persistence.working_copy_tables import working_copies

    copy = await direct.get(response.json()["working_copy_id"])
    copy.storage_mode = "managed"
    async with direct.database.transaction() as transaction:
        await transaction.connection.execute(
            update(working_copies)
            .where(working_copies.c.id == copy.id)
            .values(snapshot_json=copy.model_dump(mode="json"))
        )
    return response.json(), copy


async def test_legacy_session_rebinds_after_files_have_been_recovered(app, client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    (root / "main.py").write_text("original")
    session, old = await legacy_session(app, client, root)
    (Path(old.root_path) / "main.py").write_text("recovered")
    (root / "main.py").write_text("recovered")
    await queue_run(app, session, "next")
    current = await app.state.working_copies.get(old.id)
    assert current.storage_mode == "workspace"
    assert Path(current.root_path) == root.resolve()
    assert await asyncio.to_thread(Path(old.root_path).is_dir)


async def test_legacy_session_preserves_unrecovered_files_and_reports_both_roots(
    app, client, tmp_path
):
    from zeekagent.domain.errors import ServiceError

    root = tmp_path / "project"
    root.mkdir()
    session, old = await legacy_session(app, client, root)
    (Path(old.root_path) / "main.py").write_text("unrecovered")
    with pytest.raises(ServiceError, match="Recover") as error:
        await queue_run(app, session, "next")
    assert error.value.status_code == 409
    assert error.value.details["workspace_root"] == str(root.resolve())
    assert (Path(old.root_path) / "main.py").read_text() == "unrecovered"
    assert not (root / "main.py").exists()


async def test_direct_changes_are_inspectable_but_cannot_be_applied_again(app, client, tmp_path):
    from tests.api.test_changesets import proposal, review, submit_apply

    root = tmp_path / "project"
    root.mkdir()
    (root / "main.py").write_text("before")
    session, _ = await create_session(client, root)
    await finish_copy(app)
    (root / "main.py").write_text("after")
    resource, files = await proposal(app, client, session.json()["working_copy_id"])
    assert [item["path"] for item in files] == ["main.py"]
    resource = await review(client, resource)
    response = await submit_apply(client, resource, files)
    assert response.status_code == 409, response.text
    assert "already" in response.json()["error"]["message"]
    assert (root / "main.py").read_text() == "after"


async def test_replaced_workspace_root_is_rejected_before_next_run(app, client, tmp_path):
    from zeekagent.domain.errors import ServiceError

    root = tmp_path / "project"
    root.mkdir()
    session, _ = await create_session(client, root)
    await finish_copy(app)
    root.rename(tmp_path / "old-project")
    root.mkdir()
    with pytest.raises(ServiceError, match="directory changed"):
        await queue_run(app, session.json(), "next")


async def test_missing_workspace_reports_a_dependency_error_before_next_run(app, client, tmp_path):
    from zeekagent.domain.errors import ServiceError

    root = tmp_path / "project"
    root.mkdir()
    session, _ = await create_session(client, root)
    await finish_copy(app)
    root.rename(tmp_path / "moved-project")
    with pytest.raises(ServiceError, match="missing or inaccessible") as error:
        await queue_run(app, session.json(), "next")
    assert error.value.status_code == 409


async def test_capture_waits_for_other_session_using_the_workspace(app, client, tmp_path):
    root = tmp_path / "project"
    root.mkdir()
    first, _ = await create_session(client, root, key="first")
    await finish_copy(app)
    second, _ = await create_session(client, root, key="second")
    await finish_copy(app)
    await queue_run(app, first.json(), "run")
    assert await app.state.runs.claim("worker") is not None
    binding = await app.state.working_copies.get(second.json()["working_copy_id"])
    response = await client.post(
        f"/api/v1/working-copies/{binding.id}/changesets",
        json={},
        headers={"If-Match": f'"{binding.version}"', "Idempotency-Key": "capture"},
    )
    assert response.status_code == 409
