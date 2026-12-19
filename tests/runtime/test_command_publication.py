"""Scoped command publication preserves ownership, all-target CAS, and durable receipts."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import select

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
    OperationService,
)
from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.filesystem.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.adapters.storage.internal.application.artifacts import ArtifactService
from zeekagent.adapters.storage.internal.application.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.internal.persistence.file_ownership import (
    activate_files,
    claim_files,
)
from zeekagent.adapters.storage.internal.persistence.file_snapshots import SnapshotContentStore
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.operations import ExecutionContext
from zeekagent.domain.processes import Process
from zeekagent.domain.resources import WorkspaceCreate
from zeekagent.domain.serialization import utc_now


@pytest.fixture
async def publication(execution, tmp_path):
    runs, driver, session_id, *_ = execution
    accepted = await accept(runs, session_id)
    run = await runs.claim("publication-test")
    assert run.id == accepted.id
    database = runs.database
    from zeekagent.adapters.storage.internal.persistence.task_constraints import (
        apply_proposal,
        read_scope,
        scope_id,
    )
    from zeekagent.domain.task_constraints import TaskConstraintProposal

    # This fixture begins at command publication, after the initial user scope was resolved.
    async with database.transaction() as transaction:
        state = await read_scope(transaction.connection, scope_id(run))
        if state is not None:
            await apply_proposal(
                transaction.connection,
                state,
                TaskConstraintProposal(
                    action="keep",
                    evidence="",
                    write_scope=None,
                    release_ids=[],
                    question="",
                ),
            )
    root = tmp_path / "workspace"
    root.mkdir()
    source = {"first.txt": b"old first", "second.txt": b"old second"}
    for path, data in source.items():
        (root / path).write_bytes(data)
    workspace = await ResourceService(database).create_workspace(
        WorkspaceCreate(root_path=str(root)), "publication-workspace"
    )
    artifacts = ArtifactService(database, driver.settings)
    store = SnapshotContentStore(artifacts.blobs)
    service = OperationService(database, artifacts)
    copy = SimpleNamespace(
        id="copy", root_path=str(root), workspace_id=workspace.body["id"], session_id=session_id
    )
    tools = SimpleNamespace(
        files=ReadOnlyFiles(root),
        mutations=SimpleNamespace(writes=SimpleNamespace(store=store)),
        configuration=SimpleNamespace(development_id=run.development_id, parent_agent_binding=None),
        journal=SimpleNamespace(database=database),
        settings=driver.settings,
        run=run,
        observer=SimpleNamespace(invocation_id=None),
        file_lock=asyncio.Lock(),
        processes=SimpleNamespace(operations=service, for_operation=AsyncMock()),
    )

    async def command(after, *, directories=(), declared=None):
        snapshots = []
        for side, contents in (("before", source), ("after", after)):
            dirs = set(directories if side == "after" else ())
            for path in contents:
                parts = path.split("/")
                dirs.update("/".join(parts[:index]) for index in range(1, len(parts)))
            reference = store.publish(
                [store.put_file(path, data) for path, data in contents.items()], directories=dirs
            )
            snapshot = {
                "snapshot_id": side,
                "digest": reference.digest,
                "manifest": store.verify(reference),
                "store": store,
            }
            async with database.transaction() as transaction:
                await publish_snapshot(
                    transaction,
                    identifier=side,
                    workspace_id=copy.workspace_id,
                    session_id=session_id,
                    job_id=None,
                    reference=reference,
                    manifest=snapshot["manifest"],
                    captured_at=utc_now(),
                    owner_kind="run",
                    owner_id=run.id,
                    run_id=run.id,
                )
            snapshots.append(snapshot)
        operation = await service.register(
            "command",
            {
                "tool": "run_shell",
                "execution_scope": "command_snapshot",
                "before_snapshot_id": "before",
                "after_snapshot_id": "after",
                "write_paths": declared
                if declared is not None
                else sorted(
                    path
                    for path in source.keys() | after.keys()
                    if source.get(path) != after.get(path)
                ),
            },
            {"root_path": str(root)},
            ExecutionContext(mode="trusted_local", working_copy_id=copy.id),
            run_id=run.id,
            generation=run.generation,
        )
        process = Process(
            id="process",
            created_at=utc_now(),
            updated_at=utc_now(),
            run_id=run.id,
            job_id=None,
            generation=run.generation,
            operation_id=operation.id,
            execution_context=operation.execution_context,
            command_digest=operation.action_digest,
            status="exited",
            exit_code=0,
            termination_reason="completed",
        )
        tools.processes.for_operation.return_value = process
        operation = await service.record_result(
            await service.record_start(operation.id, operation.version),
            "succeeded",
            {
                "process_id": process.id,
                "exit_code": 0,
                "termination_reason": "completed",
                "stdout_artifact_id": None,
                "stderr_artifact_id": None,
                "before_snapshot_id": "before",
                "after_snapshot_id": "after",
            },
        )
        return operation, *snapshots

    return SimpleNamespace(
        tools=tools,
        copy=copy,
        source=source,
        command=command,
        service=service,
        authorize=AsyncMock(),
        call=FileMutationCall(logical_key="command"),
    )


async def publish(fixture, command, before, after, paths):
    from zeekagent.adapters.engines.langgraph.agent.internal.delivery.command_publication import (
        publish_command_changes,
    )

    return await publish_command_changes(
        fixture.tools, fixture.call, fixture.copy, command, before, after, paths, fixture.authorize
    )


async def test_declared_changes_publish_while_an_unrelated_child_is_active(publication):
    f = publication
    operation, before, after = await f.command({**f.source, "first.txt": b"new first"})
    async with f.tools.journal.database.transaction() as transaction:
        await claim_files(
            transaction.connection,
            f.tools.run.development_id,
            "child",
            f.tools.files.root,
            ["second.txt"],
        )
        await activate_files(
            transaction.connection,
            f.tools.run.development_id,
            "child",
            f.tools.files.root,
            "child-invocation",
            1,
        )
    result = await publish(f, operation, before, after, ["first.txt"])
    assert (f.tools.files.root / "first.txt").read_bytes() == b"new first"
    assert (f.tools.files.root / "second.txt").read_bytes() == b"old second"
    assert result["published_paths"] == ["first.txt"]
    saved = await f.service.get(result["publication_operation_id"])
    assert saved.status == "succeeded"
    assert saved.normalized_action["source_operation_id"] == operation.id


async def test_out_of_scope_difference_rejects_every_live_change(publication):
    f = publication
    operation, before, after = await f.command(
        {"first.txt": b"new first", "second.txt": b"oops"}, declared=["first.txt"]
    )
    with pytest.raises(ServiceError, match="outside.*declared"):
        await publish(f, operation, before, after, ["first.txt"])
    assert (f.tools.files.root / "first.txt").read_bytes() == b"old first"
    assert (f.tools.files.root / "second.txt").read_bytes() == b"old second"


async def test_conflict_in_last_file_prevents_first_file_from_changing(publication):
    f = publication
    operation, before, after = await f.command(
        {"first.txt": b"new first", "second.txt": b"new second"}
    )
    (f.tools.files.root / "second.txt").write_bytes(b"concurrent edit")
    with pytest.raises(ServiceError, match="changed|reviewed"):
        await publish(f, operation, before, after, ["first.txt", "second.txt"])
    assert (f.tools.files.root / "first.txt").read_bytes() == b"old first"
    assert (f.tools.files.root / "second.txt").read_bytes() == b"concurrent edit"


async def test_child_ownership_rejects_command_writeback(publication):
    f = publication
    operation, before, after = await f.command({**f.source, "first.txt": b"new first"})
    async with f.tools.journal.database.transaction() as transaction:
        await claim_files(
            transaction.connection,
            f.tools.run.development_id,
            "child",
            f.tools.files.root,
            ["first.txt"],
        )
    with pytest.raises(ServiceError, match="original file owner"):
        await publish(f, operation, before, after, ["first.txt"])
    assert (f.tools.files.root / "first.txt").read_bytes() == b"old first"


async def test_new_parent_directories_only_support_declared_files(publication):
    f = publication
    operation, before, after = await f.command({**f.source, "src/new.txt": b"created"})
    result = await publish(f, operation, before, after, ["src/new.txt"])
    assert (f.tools.files.root / "src/new.txt").read_bytes() == b"created"
    assert result["published_paths"] == ["src/new.txt"]


async def test_out_of_scope_empty_directory_rejects_publication(publication):
    f = publication
    operation, before, after = await f.command(
        {**f.source, "first.txt": b"new first"}, directories=["unexpected"]
    )
    with pytest.raises(ServiceError, match="outside.*declared"):
        await publish(f, operation, before, after, ["first.txt"])
    assert (f.tools.files.root / "first.txt").read_bytes() == b"old first"


async def test_completed_publication_reuses_receipt_without_overwriting_later_changes(publication):
    f = publication
    operation, before, after = await f.command({**f.source, "first.txt": b"new first"})
    initial = await publish(f, operation, before, after, ["first.txt"])
    (f.tools.files.root / "first.txt").write_bytes(b"later edit")
    replay = await publish(f, operation, before, after, ["first.txt"])
    assert replay == initial
    assert (f.tools.files.root / "first.txt").read_bytes() == b"later edit"


async def test_partial_apply_is_quarantined_and_never_blindly_replayed(publication, monkeypatch):
    from zeekagent.adapters.engines.langgraph.agent.internal.delivery import (
        publication_files as publication_files,
    )

    f = publication
    operation, before, after = await f.command(
        {"first.txt": b"new first", "second.txt": b"new second"}
    )
    original = publication_files.apply_item

    def interrupt(root, identity, item, store, control):
        if item.path == "second.txt":
            raise OSError("The disk stopped responding.")
        return original(root, identity, item, store, control)

    monkeypatch.setattr(publication_files, "apply_item", interrupt)
    with pytest.raises(ServiceError, match="uncertain"):
        await publish(f, operation, before, after, ["first.txt", "second.txt"])
    assert (f.tools.files.root / "first.txt").read_bytes() == b"new first"
    assert (f.tools.files.root / "second.txt").read_bytes() == b"old second"
    saved = await f.service.find_run_operation(f.tools.run.id, "command:publish")
    assert saved.status == "not_started"
    async with f.tools.journal.database.engine.connect() as connection:
        uncertain = await connection.scalar(
            select(operations.c.snapshot_json).where(
                operations.c.status == "unknown",
                operations.c.snapshot_json["normalized_action"]["tool"].as_string()
                == "apply_publication_file",
            )
        )
    assert uncertain["target"]["path"] == "second.txt"
    monkeypatch.setattr(publication_files, "apply_item", original)
    with pytest.raises(ServiceError, match="[Rr]econcil"):
        await publish(f, operation, before, after, ["first.txt", "second.txt"])
    assert (f.tools.files.root / "second.txt").read_bytes() == b"old second"
    from zeekagent.domain.artifacts import ArtifactUploadMetadata
    from zeekagent.domain.operations import Operation, OperationResolution

    pending = Operation.model_validate(uncertain)
    evidence = await f.service.artifacts.upload(
        b"Observed first.txt at its confirmed output and second.txt at its original input.",
        "text/plain",
        ArtifactUploadMetadata(purpose="evidence"),
        "publication-inspection",
    )
    await f.service.resolve(
        pending.id,
        OperationResolution(
            expected_version=pending.version,
            action_digest=pending.action_digest,
            outcome="confirmed_not_executed",
            evidence_artifact_ids=[evidence.body["id"]],
            note="The guarded target still matches the original second-file state.",
        ),
        pending.version,
        "confirm-not-executed",
    )
    remaining = []

    def record_remaining(root, identity, item, store, control):
        remaining.append(item.path)
        return original(root, identity, item, store, control)

    monkeypatch.setattr(publication_files, "apply_item", record_remaining)
    result = await publish(f, operation, before, after, ["first.txt", "second.txt"])
    assert result["published_paths"] == ["first.txt", "second.txt"]
    assert remaining == ["second.txt"]
    assert (f.tools.files.root / "first.txt").read_bytes() == b"new first"
    assert (f.tools.files.root / "second.txt").read_bytes() == b"new second"


async def test_stale_generation_cannot_publish_private_results(publication):
    f = publication
    operation, before, after = await f.command({**f.source, "first.txt": b"new first"})
    f.tools.run = f.tools.run.model_copy(update={"generation": f.tools.run.generation + 1})
    with pytest.raises(ServiceError, match="identity|generation"):
        await publish(f, operation, before, after, ["first.txt"])
    assert (f.tools.files.root / "first.txt").read_bytes() == b"old first"


async def test_concurrent_publication_retries_reuse_the_same_committed_receipt(publication):
    f = publication
    operation, before, after = await f.command({**f.source, "first.txt": b"new first"})
    receipts = await asyncio.gather(
        *(publish(f, operation, before, after, ["first.txt"]) for _ in range(3))
    )
    assert receipts[0] == receipts[1] == receipts[2]
    assert (f.tools.files.root / "first.txt").read_bytes() == b"new first"


async def test_authorization_failure_prevents_publication_start(publication):
    f = publication
    operation, before, after = await f.command({**f.source, "first.txt": b"new first"})
    f.authorize.side_effect = ServiceError("permission_denied", "The owner was paused.", 403)
    with pytest.raises(ServiceError, match="paused"):
        await publish(f, operation, before, after, ["first.txt"])
    async with f.tools.journal.database.engine.connect() as connection:
        states = list(
            await connection.scalars(
                select(operations.c.status).where(operations.c.logical_key == "command:publish")
            )
        )
    assert states == ["failed"]
    assert (f.tools.files.root / "first.txt").read_bytes() == b"old first"


async def test_preflight_rejection_is_durable_and_does_not_publish_on_later_replay(publication):
    f = publication
    operation, before, after = await f.command({**f.source, "first.txt": b"new first"})
    (f.tools.files.root / "first.txt").write_bytes(b"conflicting edit")
    with pytest.raises(ServiceError, match="changed"):
        await publish(f, operation, before, after, ["first.txt"])
    rejected = await f.service.find_run_operation(f.tools.run.id, "command:publish")
    assert rejected is not None and rejected.status == "failed"
    assert rejected.result["status"] == "rejected"
    assert rejected.result["published_paths"] == []
    (f.tools.files.root / "first.txt").write_bytes(b"old first")
    with pytest.raises(ServiceError, match="changed"):
        await publish(f, operation, before, after, ["first.txt"])
    assert (f.tools.files.root / "first.txt").read_bytes() == b"old first"
