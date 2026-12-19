"""Resolve the producing workspace's original file receipt for a current directed grant."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.delivery_file import recorded_delivery_file
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_report import (
    reply_receipt,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import publications
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import valid_grants
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import work_items
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_handoffs import HyperHandoffFileSource


async def file_source(
    connection: AsyncConnection, task_id: str, objective_id: str, handoff_id: str
) -> HyperHandoffFileSource:
    grant = valid_grants.c
    query = (
        select(
            runs.c.id,
            runs.c.generation,
            runs.c.turn_id,
            runs.c.session_id,
            work_items.c.workspace_id,
            grant.path,
            grant.digest,
            grant.artifact_ref,
            publications.c.snapshot_id,
        )
        .select_from(
            valid_grants.join(publications, publications.c.id == grant.publication_id)
            .join(runs, runs.c.id == publications.c.run_id)
            .join(work_items, work_items.c.id == grant.producer_item_id)
        )
        .where(
            grant.id == handoff_id,
            grant.recipient_item_id == task_id,
            grant.objective_id == objective_id,
        )
    )
    row = (await connection.execute(query)).mappings().one_or_none()
    if row is None:
        raise ServiceError(
            ErrorCode.RESOURCE_NOT_FOUND, "The file handoff is no longer available.", 404
        )
    receipt, _ = await reply_receipt(connection, row)
    if receipt and receipt.verification_status == "completed" and not receipt.user_ended:
        entry = await recorded_delivery_file(connection, row.id, receipt.message_id, row.path)
        if entry:
            file, revalidated = entry
            if (
                file.get("after_hash"),
                file.get("after_artifact_id"),
                file.get("after_snapshot_id"),
            ) == (
                row.digest,
                row.artifact_ref,
                row.snapshot_id,
            ):
                return HyperHandoffFileSource(
                    workspace_id=row.workspace_id,
                    session_id=row.session_id,
                    run_id=row.id,
                    generation=row.generation,
                    message_id=receipt.message_id,
                    path=row.path,
                    digest=row.digest,
                    revalidated=revalidated,
                )
    raise ServiceError(
        ErrorCode.VERSION_CONFLICT, "The original file receipt could not be verified.", 409
    )
