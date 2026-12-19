"""Journal each publication item so a resumed batch never repeats completed writes."""

import asyncio
from collections.abc import Awaitable, Callable
from functools import partial
from typing import TYPE_CHECKING, Any

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.filesystem.api.change_apply_files import (
    apply_item,
    observe,
    preflight,
)
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.domain.changes import ChangeFile
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.operations import Operation
from zeekagent.domain.publication_receipts import item_key, item_receipt

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


async def retained_items(
    tools: "FileToolMiddleware", key: str, copy_id: str, request_digest: str
) -> dict[str, Operation]:
    async with tools.journal.database.engine.connect() as connection:
        values = await connection.scalars(
            select(operations.c.snapshot_json).where(
                operations.c.snapshot_json["normalized_action"]["tool"].as_string()
                == "apply_publication_file",
                operations.c.snapshot_json["normalized_action"]["publication_key"].as_string()
                == key,
                operations.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
                == copy_id,
                operations.c.snapshot_json["normalized_action"][
                    "publication_request_digest"
                ].as_string()
                == request_digest,
            )
        )
        result = {}
        for value in values:
            operation = Operation.model_validate(value)
            receipt = item_receipt(operation)
            if operation.status in {"running", "unknown"}:
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "Reconcile this publication file before continuing the remaining batch.",
                    409,
                    details={"operation_id": operation.id, "recovery_required": True},
                )
            if operation.status == "succeeded" and operation.result != receipt:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The saved publication item receipt is invalid.",
                    409,
                )
            result[str(operation.normalized_action["item_key"])] = operation
        return result


def remaining_preflight(
    files: Any, planned: list[ChangeFile], saved: dict[str, Operation]
) -> set[str]:
    expected = []
    for item in planned:
        previous = saved.get(item_key(item))
        expected.append(
            item.model_copy(update={"before_state": item.after_state, "old_path": None})
            if previous is not None and previous.status == "succeeded"
            else item
        )
    return preflight(files.root, expected, files.max_file_bytes)


async def apply_items(
    tools: "FileToolMiddleware",
    parent: Operation,
    planned: list[ChangeFile],
    saved: dict[str, Operation],
    control: CaptureControl,
    authorize: Callable[[str], Awaitable[None]],
) -> None:
    assert tools.files is not None and tools.mutations is not None
    files, store = tools.files, tools.mutations.writes.store
    service = tools.processes.operations
    root_identity = {"device": files.root_identity[0], "inode": files.root_identity[1]}
    for item in planned:
        key = item_key(item)
        previous = saved.get(key)
        if previous is not None and previous.status == "succeeded":
            continue
        # Recheck live authority between effects; completed receipts are never replayed.
        await authorize(item.path)
        if previous is None:
            previous = await service.register(
                str(parent.normalized_action["publication_key"]) + ":item:" + key,
                {
                    "tool": "apply_publication_file",
                    "publication_key": parent.normalized_action["publication_key"],
                    "publication_request_digest": parent.normalized_action["request_digest"],
                    "publication_operation_id": parent.id,
                    "item_key": key,
                    "change": item.model_dump(mode="json"),
                    "changes": [item.model_dump(mode="json")],
                    "before_snapshot_id": parent.normalized_action["before_snapshot_id"],
                    "after_snapshot_id": parent.normalized_action["after_snapshot_id"],
                },
                {**parent.target, "path": item.path},
                parent.execution_context,
                run_id=tools.run.id,
                generation=tools.run.generation,
                invocation_id=tools.observer.invocation_id,
            )
        from sqlalchemy.dialects.sqlite import insert

        from zeekagent.adapters.storage.api.operation_tables import retention_pins

        async with tools.journal.database.transaction() as transaction:
            for side in ("before", "after"):
                await transaction.connection.execute(
                    insert(retention_pins)
                    .values(
                        target_kind="snapshot",
                        target_id=parent.normalized_action[side + "_snapshot_id"],
                        owner_kind="operation",
                        owner_id=previous.id,
                        reason="Publication item recovery evidence",
                    )
                    .on_conflict_do_nothing()
                )
        lease = await service.record_start(previous.id, previous.version)
        try:
            await owned_thread(
                partial(apply_item, files.root, root_identity, item, store.blobs, control),
                control,
            )
            observed = await owned_thread(
                partial(observe, files.root, item.path, files.max_file_bytes), control
            )
            if observed != item.after_state:
                raise ServiceError(
                    ErrorCode.MERGE_CONFLICT, "The published file changed before confirmation.", 409
                )
            await service.record_result(lease, "succeeded", item_receipt(lease.operation))
        except BaseException as error:
            current = await service.get(lease.operation.id)
            if current.status == "running":
                await service.record_result(lease, "unknown", None)
            if isinstance(error, asyncio.CancelledError):
                raise
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "A publication file has an uncertain result. "
                "Keep completed items and reconcile this file.",
                409,
                details={"operation_id": lease.operation.id, "recovery_required": True},
            ) from error
