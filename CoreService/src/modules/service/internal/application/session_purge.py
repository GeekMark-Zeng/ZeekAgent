"""Resume journaled session cleanup while retaining shared history and original project files."""

from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, select, update

from zeekagent.domain.jobs import SessionDeleteJobResult
from zeekagent.modules.storage.api import conversation_tables as history
from zeekagent.modules.storage.api.job_tables import jobs
from zeekagent.modules.storage.api.jobs import JobLease
from zeekagent.modules.storage.api.operation_tables import retention_pins
from zeekagent.modules.storage.api.search import remove_unretained_message_indexes
from zeekagent.modules.storage.api.transactions import Transaction

if TYPE_CHECKING:
    from zeekagent.modules.service.internal.application.resource_lifecycle import ResourceLifecycle


async def purge_messages(
    transaction: Transaction, session_id: str, *, candidates: set[str] | None = None
) -> tuple[int, int]:
    if candidates is None:
        candidates = set(
            (
                await transaction.connection.execute(
                    select(history.session_messages.c.message_id).where(
                        history.session_messages.c.session_id == session_id
                    )
                )
            ).scalars()
        )
        candidates.update(
            (
                await transaction.connection.execute(
                    select(history.messages.c.id).where(
                        history.messages.c.owner_session_id == session_id
                    )
                )
            ).scalars()
        )
        await transaction.connection.execute(
            delete(history.session_messages).where(
                history.session_messages.c.session_id == session_id
            )
        )
    deleted = retained = 0
    for identifier in candidates:
        current = (
            (
                await transaction.connection.execute(
                    select(history.messages).where(history.messages.c.id == identifier)
                )
            )
            .mappings()
            .one()
        )
        versions = {
            row or current["version"]
            for row in (
                await transaction.connection.execute(
                    select(history.session_messages.c.frozen_version).where(
                        history.session_messages.c.message_id == identifier
                    )
                )
            ).scalars()
        }
        pinned = (
            await transaction.connection.execute(
                select(retention_pins.c.target_id).where(
                    retention_pins.c.target_kind == "message_version",
                    retention_pins.c.target_id.startswith(identifier + ":"),
                )
            )
        ).scalars()
        versions.update(int(value.rsplit(":", 1)[1]) for value in pinned)
        await remove_unretained_message_indexes(transaction.connection, identifier, versions)
        await transaction.connection.execute(
            delete(history.message_versions).where(
                history.message_versions.c.message_id == identifier,
                history.message_versions.c.version.not_in(versions),
            )
        )
        if versions:
            retained += 1
            value = await transaction.connection.scalar(
                select(history.message_versions.c.snapshot_json).where(
                    history.message_versions.c.message_id == identifier,
                    history.message_versions.c.version == max(versions),
                )
            )
            assert isinstance(value, dict)
            await transaction.connection.execute(
                update(history.messages)
                .where(history.messages.c.id == identifier)
                .values(
                    version=max(versions),
                    content_json=value["content_blocks"],
                    content_digest=value["content_digest"],
                    source_ids=value["source_ids"],
                )
            )
        else:
            await transaction.connection.execute(
                delete(history.messages).where(history.messages.c.id == identifier)
            )
            deleted += 1
    return deleted, retained


async def prepare_cleanup(service: "ResourceLifecycle", lease: JobLease) -> dict[str, Any]:
    from zeekagent.modules.service.internal.application.session_catalog_cleanup import (
        finish_catalog,
    )
    from zeekagent.modules.service.internal.application.session_cleanup_batches import (
        reclaim_private,
    )
    from zeekagent.modules.service.internal.application.session_cleanup_inventory import (
        discover_inventory,
    )

    async with service.database.engine.connect() as connection:
        payload = await connection.scalar(
            select(jobs.c.payload_json).where(jobs.c.id == lease.job.id)
        )
    assert isinstance(payload, dict)
    # Original cleanup journals remain resumable without repeating metadata reclamation.
    if payload.get("cleanup") is not None:
        return dict(payload["cleanup"])
    inventory = await discover_inventory(service, lease)
    await reclaim_private(service, lease.job.id, inventory)
    return await finish_catalog(service, lease.job.id, inventory)


async def purge_session(service: "ResourceLifecycle", lease: JobLease) -> SessionDeleteJobResult:
    from zeekagent.modules.service.internal.application.session_blob_cleanup import reclaim_blobs
    from zeekagent.modules.service.internal.application.task_cache_cleanup import remove_task_caches

    plan = await prepare_cleanup(service, lease)
    async with service.database.maintenance.reclaim_when_idle():
        await remove_task_caches(service, plan.get("task_caches", []))
    # Retired private threads have no admitted reader or writer. The saver keeps its native
    # transaction, cancellation joining and shared payload reference-count guarantees.
    for thread_id in plan["threads"]:
        await service.saver.adelete_thread(thread_id)
    result = SessionDeleteJobResult.model_validate(plan["result"])
    result.deleted_blobs = await reclaim_blobs(service, plan["blobs"])
    return result
