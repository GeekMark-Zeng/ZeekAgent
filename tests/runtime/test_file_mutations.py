"""Managed file effects, permission ceilings, snapshots, and uncertain outcomes."""

import asyncio
import threading
from pathlib import Path

import pytest
from sqlalchemy import select

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import install_transport, messages, workspace_session
from zeekagent.adapters.engines.langgraph.execution.internal.application.changesets import (
    ChangeSetService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
    OperationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.workspace_files import (
    WorkspaceFileService,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.filesystem.internal.integrations.file_writes import FileWrites
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.jobs import JobService
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest
from zeekagent.adapters.storage.internal.persistence.operation_tables import (
    operations,
    retention_pins,
)
from zeekagent.adapters.storage.internal.persistence.task_constraints import (
    apply_proposal,
    read_scope,
    scope_id,
)
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots
from zeekagent.domain.changes import ChangeSetCreate
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.runs import RunCancel
from zeekagent.domain.task_constraints import TaskConstraintProposal


async def services(execution, session):
    runs, driver, *_ = execution
    jobs = JobService(runs.database)
    artifacts = ArtifactService(runs.database, driver.settings)
    copies = WorkspaceFileService(runs.database, driver.settings, jobs, artifacts)
    resource = await ResourceService(runs.database).get_session(session)
    return await copies.get(resource.working_copy_id), copies, jobs


async def resolve_file_scope(runs, run):
    """Admit the fixture's greeting before entering the low-level file-effect boundary."""
    async with runs.database.transaction() as transaction:
        state = await read_scope(transaction.connection, scope_id(run))
        assert state is not None
        await apply_proposal(
            transaction.connection,
            state,
            TaskConstraintProposal(
                action="keep", evidence="", write_scope=None, release_ids=[], question=""
            ),
        )


async def effect_rows(runs, run_id):
    async with runs.database.engine.connect() as connection:
        return list(
            (
                await connection.execute(
                    select(operations.c.snapshot_json).where(operations.c.run_id == run_id)
                )
            ).scalars()
        )


@pytest.mark.parametrize("path", ["src/new.txt", ".plan/task.md"])
async def test_native_write_saves_snapshots_and_updates_the_workspace(execution, tmp_path, path):
    runs, driver, *_ = execution
    original = tmp_path / "project"
    session = await workspace_session(execution, original)
    requests = install_transport(execution, [("write_file", {"path": path, "content": "new text"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    copy, copies, _ = await services(execution, session)
    assert (Path(copy.root_path) / path).read_text() == "new text"
    assert (original / path).read_text() == "new text"
    (row,) = await effect_rows(runs, run.id)
    assert row["status"] == "succeeded"
    result = row["result"]
    assert result["digest"] == content_digest(b"new text")
    metadata, content = await copies.artifacts.content(result["after_file_artifact_id"])
    assert content == b"new text"
    assert metadata.digest == result["digest"]
    generated = await copies.artifacts.list_run(run.id)
    assert result["after_file_artifact_id"] in {item.id for item in generated.items}
    assert len(requests) == 2
    async with runs.database.engine.connect() as connection:
        before = await connection.scalar(
            select(file_snapshots.c.snapshot_json).where(
                file_snapshots.c.id == result["before_snapshot_id"]
            )
        )
        after = await connection.scalar(
            select(file_snapshots.c.snapshot_json).where(
                file_snapshots.c.id == result["after_snapshot_id"]
            )
        )
        pins = list(
            (
                await connection.execute(
                    select(retention_pins.c.target_id).where(retention_pins.c.owner_id == row["id"])
                )
            ).scalars()
        )
    assert set(pins) == {result["before_snapshot_id"], result["after_snapshot_id"]}
    assert path not in {
        entry.path
        for entry in copies.store.verify(SnapshotBlob.model_validate(before["manifest"])).files
    }
    assert (
        copies.store.read_file(SnapshotBlob.model_validate(after["manifest"]), path) == b"new text"
    )


@pytest.mark.parametrize(
    "tool,args,expected",
    [
        (
            "write_file",
            {
                "path": "file.txt",
                "content": "overwritten",
                "expected_digest": content_digest(b"copy content"),
            },
            "overwritten",
        ),
        (
            "edit_file",
            {
                "path": "file.txt",
                "expected_digest": content_digest(b"copy content"),
                "edits": [{"old_text": "copy", "new_text": "edited"}],
            },
            "edited content",
        ),
        (
            "delete_file",
            {"path": "file.txt", "expected_digest": content_digest(b"copy content")},
            None,
        ),
    ],
)
async def test_existing_file_mutations_use_digest_preconditions(
    execution, tmp_path, tool, args, expected
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    install_transport(execution, [(tool, args)])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    copy, _, _ = await services(execution, session)
    target = Path(copy.root_path) / "file.txt"
    assert (target.read_text() if target.exists() else None) == expected
    assert (await effect_rows(runs, run.id))[0]["status"] == "succeeded"


@pytest.mark.parametrize(
    "tool,args",
    [
        ("write_file", {"path": "file.txt", "content": "blind overwrite"}),
        ("delete_file", {"path": ".", "expected_digest": content_digest(b"copy content")}),
        ("write_file", {"path": ".git", "content": "forbidden"}),
    ],
)
async def test_rejected_mutation_has_no_effect_or_started_operation(
    execution, tmp_path, tool, args
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    install_transport(execution, [(tool, args)])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert await effect_rows(runs, run.id) == []
    copy, _, _ = await services(execution, session)
    assert (Path(copy.root_path) / "file.txt").read_text() == "copy content"
    result = next(item for item in await messages(runs, session) if item["role"] == "tool")
    assert result["content_blocks"][0]["data"]["status"] == "error"


async def test_file_effect_failure_is_quarantined_without_followup_model(
    execution, tmp_path, monkeypatch
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    original = FileWrites.apply

    def lose_result(self, prepared, control):
        original(self, prepared, control)
        raise OSError("The effect receipt was lost.")

    monkeypatch.setattr(FileWrites, "apply", lose_result)
    requests = install_transport(
        execution,
        [
            ("write_file", {"path": "new.txt", "content": "written"}),
            ("write_file", {"path": "later.txt", "content": "must not run"}),
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "recovery_required"
    (row,) = await effect_rows(runs, run.id)
    assert row["status"] == "unknown"
    assert len(requests) == 1
    copy, _, _ = await services(execution, session)
    expected = {"new.txt": "written", "later.txt": "must not run"}
    started = row["normalized_action"]["arguments"]["path"]
    assert started in expected
    # Independent native tool calls may acquire the file lock in either order.
    # Exactly the recorded unknown effect may exist; no other write may follow it.
    assert (Path(copy.root_path) / started).read_text() == expected[started]
    assert all(not (Path(copy.root_path) / name).exists() for name in expected if name != started)


async def test_revocation_after_snapshot_still_prevents_dispatch(execution, tmp_path, monkeypatch):
    runs, driver, _, _, config_path, config = execution
    session = await workspace_session(execution, tmp_path / "project")
    publish = FileMutationService.publish

    async def revoke(self, *args):
        value = await publish(self, *args)
        from tests.runtime.test_session_permissions import set_permission
        from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
            ResourceService,
        )

        await set_permission(ResourceService(runs.database), session, "workspace_readonly")
        return value

    monkeypatch.setattr(FileMutationService, "publish", revoke)
    install_transport(execution, [("write_file", {"path": "new.txt", "content": "forbidden"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    copy, _, _ = await services(execution, session)
    assert not (Path(copy.root_path) / "new.txt").exists()
    assert (await effect_rows(runs, run.id))[0]["status"] == "not_started"


@pytest.mark.parametrize("path", [".env", ".cache/generated.txt"])
async def test_generated_ignored_file_remains_reviewable(execution, tmp_path, path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    install_transport(execution, [("write_file", {"path": path, "content": "EXAMPLE=value"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    copy, copies, jobs = await services(execution, session)
    changes = ChangeSetService(runs.database, copies, jobs)
    await changes.create(copy.id, ChangeSetCreate(), copy.version, "review")
    lease = await jobs.claim_next({"changeset"})
    result = await changes.execute(lease)
    await jobs.finish(lease, "succeeded", result=result)
    async with runs.database.engine.connect() as connection:
        from zeekagent.adapters.storage.internal.persistence.change_tables import change_files

        files = list((await connection.execute(select(change_files.c.snapshot_json))).scalars())
    assert any(item["path"] == path and item["kind"] == "add" for item in files)


async def test_cancel_during_file_effect_preserves_unknown_state(execution, tmp_path, monkeypatch):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    entered, exited = threading.Event(), threading.Event()
    original = FileWrites.apply

    def wait_after_write(self, prepared, control):
        original(self, prepared, control)
        entered.set()
        try:
            while not control.stop.wait(0.01):
                control.check()
            control.check()
        finally:
            exited.set()

    monkeypatch.setattr(FileWrites, "apply", wait_after_write)
    install_transport(execution, [("write_file", {"path": "new.txt", "content": "written"})])
    run = await accept(runs, session)
    task = asyncio.create_task(driver.execute(await runs.claim("worker")))
    try:
        assert await asyncio.to_thread(entered.wait, 8)
        current = await runs.get(run.id)
        await runs.cancel(
            run.id,
            RunCancel(expected_version=current.version, expected_generation=current.generation),
            current.version,
            "cancel",
        )
        async with asyncio.timeout(10):
            await task
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
    assert exited.is_set()
    assert (await runs.get(run.id)).status == "recovery_required"
    assert (await effect_rows(runs, run.id))[0]["status"] == "unknown"


@pytest.mark.parametrize("replace_all,expected", [(False, "same same"), (True, "new new")])
async def test_exact_edit_rejects_ambiguity_unless_all_matches_are_requested(
    execution, tmp_path, replace_all, expected
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    copy, _, _ = await services(execution, session)
    (Path(copy.root_path) / "file.txt").write_text("same same")
    install_transport(
        execution,
        [
            (
                "edit_file",
                {
                    "path": "file.txt",
                    "expected_digest": content_digest(b"same same"),
                    "edits": [{"old_text": "same", "new_text": "new", "replace_all": replace_all}],
                },
            )
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert (Path(copy.root_path) / "file.txt").read_text() == expected
    assert len(await effect_rows(runs, run.id)) == int(replace_all)


async def test_session_readonly_ceiling_applies_to_all_workspace_directories(execution, tmp_path):
    runs, driver, _, _, path, config = execution
    session = await workspace_session(execution, tmp_path / "project")
    from tests.runtime.test_session_permissions import set_permission
    from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
        ResourceService,
    )

    await set_permission(ResourceService(runs.database), session, "workspace_readonly")
    install_transport(execution, [("write_file", {"path": ".plan/task.md", "content": "denied"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert await effect_rows(runs, run.id) == []


async def test_cancellation_after_operation_claim_does_not_leave_a_running_effect(
    execution, tmp_path, monkeypatch
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    claim = OperationService.record_start

    async def cancel_after_claim(self, identifier, version):
        await claim(self, identifier, version)
        raise asyncio.CancelledError()

    monkeypatch.setattr(OperationService, "record_start", cancel_after_claim)
    install_transport(execution, [("write_file", {"path": "new.txt", "content": "not dispatched"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "recovery_required"
    assert (await effect_rows(runs, run.id))[0]["status"] == "unknown"
    copy, _, _ = await services(execution, session)
    assert not (Path(copy.root_path) / "new.txt").exists()


async def test_file_artifact_keeps_target_name_when_content_is_deduplicated(execution, tmp_path):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    install_transport(execution, [("write_file", {"path": "aaa.txt", "content": "copy content"})])
    run = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    assert (await runs.get(run.id)).status == "succeeded"
    _, copies, _ = await services(execution, session)
    (operation,) = await effect_rows(runs, run.id)
    artifact = await copies.artifacts.get(operation["result"]["after_file_artifact_id"])
    assert artifact.filename == "aaa.txt"
