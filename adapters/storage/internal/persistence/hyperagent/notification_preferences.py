"""The local user's visual reminder choices are independent of work and read receipts."""

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.adapters.storage.internal.persistence.transactions import (
    Database,
    MutationResult,
    Transaction,
    database_epoch,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_notifications import (
    HyperNotificationPreferences,
    HyperNotificationPreferencesPatch,
)
from zeekagent.domain.serialization import content_digest

SETTING = "hyperagent.notification_preferences"


async def read_preferences(conn: AsyncConnection) -> HyperNotificationPreferences:
    row = (
        await conn.execute(
            select(service_meta.c.version, service_meta.c.value_json).where(
                service_meta.c.key == SETTING
            )
        )
    ).one_or_none()
    return HyperNotificationPreferences(
        database_epoch=await database_epoch(conn),
        version=row.version if row else 1,
        **(row.value_json if row else {}),
    )


async def includes_stage_badge(conn: AsyncConnection) -> bool:
    value = await conn.scalar(
        select(service_meta.c.value_json["stage_badge"].as_boolean()).where(
            service_meta.c.key == SETTING
        )
    )
    return value is not False


async def update_preferences(
    database: Database, body: HyperNotificationPreferencesPatch, key: str, version: int
) -> MutationResult:
    changes = body.model_dump(exclude={"database_epoch"}, exclude_unset=True)

    async def save(tx: Transaction) -> MutationResult:
        current = await read_preferences(tx.connection)
        if current.version != version:
            raise ServiceError(
                ErrorCode.VERSION_CONFLICT, "The notification preferences changed.", 412
            )
        updated = current.model_copy(update=changes)
        if updated != current:
            updated.version += 1
            value = updated.model_dump(exclude={"database_epoch", "version"})
            if version == 1:
                await tx.connection.execute(
                    insert(service_meta).values(
                        key=SETTING, value_json=value, version=updated.version
                    )
                )
            else:
                await tx.update_versioned(
                    service_meta, SETTING, version, {"value_json": value}, key_column="key"
                )
            await tx.append_event(
                EventDraft(
                    type="configuration.changed",
                    payload={
                        "resource_kind": "hyper_notification_preferences",
                        "resource_id": "hyperagent",
                        "version": updated.version,
                        "config_digest": content_digest(value),
                    },
                )
            )
        return MutationResult(
            status_code=200,
            body=updated.model_dump(mode="json"),
            headers={"ETag": f'"{updated.version}"'},
        )

    return await database.mutate(
        "PATCH",
        "/api/v1/hyperagent/notification-preferences",
        key,
        body.model_dump(exclude_unset=True),
        save,
        semantic_headers={"If-Match": f'"{version}"'},
        expected_database_epoch=body.database_epoch,
    )
