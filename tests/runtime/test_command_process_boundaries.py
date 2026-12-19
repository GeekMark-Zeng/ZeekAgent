"""Only validated snapshot command records can bypass live workspace writer barriers."""

import copy

import pytest
from sqlalchemy import select, update

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_validation_parallelism import active_validation, independent_write
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import operations
from zeekagent.adapters.storage.internal.persistence.process_tables import processes
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.operations import Operation
from zeekagent.domain.processes import ScopedShellInput
from zeekagent.domain.serialization import content_digest


async def make_snapshot_command(parent, *, invalid=None):
    database = parent.journal.database
    async with database.transaction() as transaction:
        row = (
            await transaction.connection.execute(
                select(processes.c.id, processes.c.snapshot_json).where(
                    processes.c.run_id == parent.run.id
                )
            )
        ).one()
        identifier, process = row
        value = await transaction.connection.scalar(
            select(operations.c.snapshot_json).where(operations.c.id == process["operation_id"])
        )
        operation = Operation.model_validate(value)
        action = {
            **operation.normalized_action,
            "tool": "run_shell",
            "execution_scope": "command_snapshot",
            "arguments": ScopedShellInput(command="check", write_paths=[]).model_dump(mode="json"),
            "write_paths": [],
            "after_snapshot_id": "future-private-output",
        }
        if invalid == "unbounded":
            action["arguments"]["write_paths"] = None
        elif invalid == "scope-mismatch":
            action["write_paths"] = ["other.txt"]
        elif invalid == "background":
            action["arguments"]["background"] = True
        elif invalid == "host-fallback":
            action["arguments"].update(
                sandbox_permissions="require_escalated", justification="escape"
            )
        elif invalid == "snapshot-alias":
            action["after_snapshot_id"] = action["before_snapshot_id"]
        elif invalid == "snapshot-digest":
            action["snapshot_digest"] = "sha256:" + "0" * 64
        context = operation.execution_context.model_dump(mode="json")
        digest = content_digest(
            {"action": action, "target": operation.target, "execution_context": context}
        )
        changed = operation.model_copy(
            update={"normalized_action": action, "action_digest": digest}
        )
        process = copy.deepcopy(process)
        process["command_digest"] = digest
        if invalid == "stale-generation":
            process["generation"] += 1
        if invalid == "unknown":
            changed = changed.model_copy(update={"status": "unknown"})
        await transaction.connection.execute(
            update(operations)
            .where(operations.c.id == operation.id)
            .values(status=changed.status, snapshot_json=changed.model_dump(mode="json"))
        )
        await transaction.connection.execute(
            update(processes).where(processes.c.id == identifier).values(snapshot_json=process)
        )


async def test_private_command_does_not_block_independent_file_writes_or_snapshots(
    execution, tmp_path, monkeypatch
):
    async with active_validation(execution, tmp_path, monkeypatch) as (parent, _, _, release):
        await make_snapshot_command(parent)
        receipt = await independent_write(parent)
        assert receipt["path"] == "independent.txt"
        assert parent.files.target("independent.txt").read_text() == "independent work"
        snapshot = await PipelineSnapshots(parent).capture(fenced=True)
        assert snapshot is not None
        assert not release.is_set()


@pytest.mark.parametrize(
    "invalid",
    [
        "unbounded",
        "scope-mismatch",
        "background",
        "host-fallback",
        "snapshot-alias",
        "snapshot-digest",
        "stale-generation",
        "unknown",
    ],
)
async def test_inconsistent_or_unknown_snapshot_command_remains_a_writer(
    execution, tmp_path, monkeypatch, invalid
):
    async with active_validation(execution, tmp_path, monkeypatch) as (parent, _, _, _):
        await make_snapshot_command(parent, invalid=invalid)
        with pytest.raises(ServiceError):
            await independent_write(parent)
        assert not parent.files.target("independent.txt").exists()
