"""Command publication participates in capture and unknown-effect safety boundaries."""

import pytest
from sqlalchemy import select

from tests.runtime.test_command_process_boundaries import make_snapshot_command
from tests.runtime.test_command_publication import publication as publication
from tests.runtime.test_command_publication import publish
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_validation_parallelism import active_validation
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
    FileMutationService,
    mutated_paths,
)
from zeekagent.adapters.filesystem.internal.integrations.file_writes import FileWrites
from zeekagent.adapters.filesystem.internal.persistence.workspace_capture import (
    StableCapture,
)
from zeekagent.adapters.filesystem.internal.persistence.workspace_git import CaptureControl
from zeekagent.adapters.storage.internal.persistence.fork_anchors import (
    invalidate_snapshot,
    snapshot_epoch,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.domain.errors import ServiceError


async def test_published_ignored_source_file_remains_in_future_workspace_captures(publication):
    f = publication
    path = ".cache/generated.txt"
    command, before, after = await f.command({**f.source, path: b"published source"})
    await publish(f, command, before, after, [path])
    written = await mutated_paths(f.tools.journal.database, f.copy.id)
    capture = StableCapture(
        f.tools.mutations.writes.store,
        f.tools.settings.working_copies,
        CaptureControl(10),
        force_include=written,
    )
    root = f.tools.files.root
    state = root.stat()
    tree = capture.capture(
        root, {"device": state.st_dev, "inode": state.st_ino}, expected_git=False
    )
    assert f.tools.mutations.writes.store.read_file(tree.manifest, path) == b"published source"


async def test_unknown_publication_blocks_later_file_tools_even_without_a_running_process(
    publication,
):
    f = publication
    command, *_ = await f.command(f.source)
    pending = await f.service.register(
        "lost-publication",
        {"tool": "apply_command_changes", "source_operation_id": command.id},
        {"root_path": f.copy.root_path},
        command.execution_context,
        run_id=f.tools.run.id,
        generation=f.tools.run.generation,
    )
    await f.service.record_result(
        await f.service.record_start(pending.id, pending.version), "unknown", None
    )
    writer = FileMutationService(
        f.service,
        f.tools.settings,
        FileWrites(f.tools.files, f.tools.mutations.writes.store),
        f.tools.run,
        None,
    )
    with pytest.raises(ServiceError, match="pending effect"):
        await writer.execute(
            "write_file",
            {"path": "later.txt", "content": "must not write"},
            f.copy,
            FileMutationCall("later-write"),
            CaptureControl(10),
            f.authorize,
            f.authorize,
        )
    assert not (f.tools.files.root / "later.txt").exists()


async def test_private_command_preserves_live_snapshot_epoch_but_publication_invalidates_it(
    execution, tmp_path, monkeypatch
):
    from zeekagent.domain.operations import Operation

    async with active_validation(execution, tmp_path, monkeypatch) as (parent, driver, _, _):
        await make_snapshot_command(parent)
        copy = await parent.copy()
        async with parent.journal.database.transaction() as transaction:
            saved = await transaction.connection.scalar(
                select(operations.c.snapshot_json).where(operations.c.run_id == parent.run.id)
            )
            command = Operation.model_validate(saved)
            readonly = frozenset({command.id})
            before = await snapshot_epoch(transaction.connection, copy.id, readonly_ids=readonly)
            assert before is not None
            await invalidate_snapshot(transaction, command)
            assert (
                await snapshot_epoch(transaction.connection, copy.id, readonly_ids=readonly)
                == before
            )
        publication_operation = await driver.processes.operations.register(
            "publish-files",
            {"tool": "apply_command_changes", "source_operation_id": command.id},
            command.target,
            command.execution_context,
            run_id=parent.run.id,
            generation=parent.run.generation,
            invocation_id=parent.observer.invocation_id,
        )
        lease = await driver.processes.operations.record_start(
            publication_operation.id, publication_operation.version
        )
        await driver.processes.operations.record_result(lease, "succeeded", {})
        async with parent.journal.database.transaction() as transaction:
            assert (
                await snapshot_epoch(transaction.connection, copy.id, readonly_ids=readonly)
                == before + 1
            )
