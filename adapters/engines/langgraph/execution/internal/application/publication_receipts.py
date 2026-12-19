"""Reconcile publication items from fixed snapshots and current guarded file observations."""

import asyncio

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.internal.application.file_receipts import (
    PreparedFileReceipt,
)
from zeekagent.adapters.filesystem.api.change_apply_files import check_root, observe
from zeekagent.adapters.filesystem.api.file_reads import ReadOnlyFiles
from zeekagent.adapters.storage.api.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.file_snapshots import SnapshotContentStore
from zeekagent.adapters.storage.api.operation_tables import operations, retention_pins
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.changes import ChangeFile
from zeekagent.domain.file_snapshots import SnapshotBlob
from zeekagent.domain.operations import Operation
from zeekagent.domain.publication_receipts import item_key, item_receipt, publication_receipt
from zeekagent.domain.serialization import content_digest


async def prepare_publication_receipt(
    service: ArtifactService,
    operation: Operation,
    result: JsonValue,
) -> PreparedFileReceipt:
    action = operation.normalized_action
    item = action.get("tool") == "apply_publication_file"
    receipt = item_receipt(operation) if item else publication_receipt(result, operation)
    if item and result != receipt:
        raise ValueError("The publication item receipt does not match its effect.")
    prepared = PreparedFileReceipt(receipt)
    if operation.action_digest != content_digest(
        {
            "action": action,
            "target": operation.target,
            "execution_context": operation.execution_context.model_dump(mode="json"),
        }
    ):
        raise ValueError("The publication effect identity changed.")
    async with service.database.engine.connect() as connection:
        if item:
            value = await connection.scalar(
                select(operations.c.snapshot_json).where(
                    operations.c.id == action.get("publication_operation_id"),
                )
            )
            parent = Operation.model_validate(value)
            if parent.normalized_action.get("tool") not in {
                "apply_command_changes",
                "apply_task_changes",
            }:
                raise ValueError("The publication item has no admitted parent.")
            parent_changes = parent.normalized_action.get("changes")
            if not isinstance(parent_changes, list):
                raise ValueError("The publication parent has no frozen changes.")
            if (
                parent.execution_context != operation.execution_context
                or parent.target.get("root_path") != operation.target.get("root_path")
                or parent.normalized_action.get("publication_key") != action.get("publication_key")
                or action.get("item_key")
                not in {item_key(ChangeFile.model_validate(change)) for change in parent_changes}
            ):
                raise ValueError("The publication item exceeds its admitted parent.")
        else:
            parent = operation
            value = await connection.scalar(
                select(agent_tasks.c.snapshot_json).where(
                    agent_tasks.c.id == action.get("source_task_id"),
                )
            )
            task = AgentTask.model_validate(value)
            paths = action.get("write_paths")
            epoch = action.get("source_epoch")
            if (
                not isinstance(paths, list)
                or not all(isinstance(path, str) for path in paths)
                or type(epoch) is not int
            ):
                raise ValueError("The publication task scope is invalid.")
            assert isinstance(epoch, int)
            if (
                task.contract.purpose != "implementation"
                or not {str(path) for path in paths} <= set(task.contract.writable_paths)
                or not 0 < epoch <= task.execution_epoch
            ):
                raise ValueError("The publication does not match its original task.")
        store = SnapshotContentStore(service.blobs)
        for side in ("before", "after"):
            identifier = action.get(side + "_snapshot_id")
            row = (
                (
                    await connection.execute(
                        select(file_snapshots).where(
                            file_snapshots.c.id == identifier,
                            file_snapshots.c.workspace_id == operation.target.get("workspace_id"),
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
            pin = await connection.scalar(
                select(retention_pins.c.owner_id).where(
                    retention_pins.c.target_id == identifier,
                    retention_pins.c.target_kind == "snapshot",
                    retention_pins.c.owner_id == operation.id,
                    retention_pins.c.owner_kind == "operation",
                )
            )
            if row is None or pin != operation.id:
                raise ValueError("The publication recovery snapshot is unowned or unavailable.")
            prepared.snapshots[str(identifier)] = dict(row)
            await asyncio.to_thread(
                store.verify, SnapshotBlob.model_validate(row["snapshot_json"]["manifest"])
            )
    await check_publication_state(parent, action.get("changes", []), "after")
    return prepared


async def check_publication_state(operation: Operation, changes: JsonValue, side: str) -> None:
    from pathlib import Path

    root = operation.target.get("root_path")
    identity = operation.normalized_action.get("root_identity")
    if not isinstance(root, str) or not isinstance(identity, dict):
        raise ValueError("The publication has no guarded root identity.")

    if not isinstance(changes, list):
        raise ValueError("The publication changes are invalid.")
    device, inode = identity.get("device"), identity.get("inode")
    if not isinstance(device, int) or not isinstance(inode, int):
        raise ValueError("The publication root identity is invalid.")
    expected_identity = {"device": device, "inode": inode}

    def check() -> None:
        files = ReadOnlyFiles(Path(root))
        check_root(files.root, expected_identity)
        for value in changes:
            change = ChangeFile.model_validate(value)
            expected = change.before_state if side == "before" else change.after_state
            if observe(files.root, change.path, files.max_file_bytes) != expected:
                raise ValueError(
                    "The observed publication file does not support this reconciliation."
                )

    await asyncio.to_thread(check)


async def check_unexecuted_publication(service: ArtifactService, operation: Operation) -> None:
    action = operation.normalized_action
    async with service.database.engine.connect() as connection:
        if action.get("tool") == "apply_publication_file":
            value = await connection.scalar(
                select(operations.c.snapshot_json).where(
                    operations.c.id == action.get("publication_operation_id"),
                )
            )
            parent = Operation.model_validate(value)
        else:
            parent = operation
            completed = await connection.scalar(
                select(operations.c.id)
                .where(
                    operations.c.snapshot_json["normalized_action"]["publication_key"].as_string()
                    == action.get("publication_key"),
                    operations.c.snapshot_json["normalized_action"]["tool"].as_string()
                    == "apply_publication_file",
                    operations.c.status == "succeeded",
                )
                .limit(1)
            )
            if completed is not None:
                raise ValueError(
                    "This batch already contains confirmed writes; reconcile its remaining files."
                )
    await check_publication_state(parent, action.get("changes", []), "before")
