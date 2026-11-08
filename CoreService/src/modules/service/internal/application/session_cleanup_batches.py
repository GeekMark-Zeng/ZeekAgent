"""Reclaim private metadata in restartable short transactions, yielding between batches."""

import asyncio
import json
from typing import TYPE_CHECKING, Any

from sqlalchemy import Table, delete, select, tuple_, update
from sqlalchemy.sql.elements import ColumnElement

from zeekagent.modules.service.internal.application.session_cleanup_inventory import (
    predicate,
    save_progress,
)
from zeekagent.modules.storage.api import conversation_tables as history
from zeekagent.modules.storage.api.cleanup_references import identities
from zeekagent.modules.storage.api.lifecycle_records import delete_rows, retire_replays
from zeekagent.modules.storage.api.operation_tables import retention_pins
from zeekagent.modules.storage.api.tables import events, metadata
from zeekagent.modules.storage.api.transactions import Transaction

if TYPE_CHECKING:
    from zeekagent.modules.service.internal.application.resource_lifecycle import ResourceLifecycle

BATCH_SIZE = 128


async def delete_batch(
    transaction: Transaction, table: Table, condition: ColumnElement[bool]
) -> bool:
    columns = list(table.primary_key)
    keys = (
        await transaction.connection.execute(select(*columns).where(condition).limit(BATCH_SIZE))
    ).all()
    if not keys:
        return False
    await transaction.connection.execute(delete(table).where(tuple_(*columns).in_(keys)))
    return True


async def reclaim_private(
    service: "ResourceLifecycle", job_id: str, inventory: dict[str, Any]
) -> None:
    from zeekagent.modules.service.internal.application.session_purge import purge_messages

    database = service.database
    progress = inventory["progress"]
    identifier = inventory["session_id"]
    private_pins: list[dict[str, Any]] = []
    pin_offset = 0
    if progress["phase"] == "pins":
        # Admission fenced these owners against new work. On retry, rediscover remaining keys;
        # committed pin batches are already absent, so no large pin journal is necessary.
        async with database.maintenance.use(control=True), database.engine.connect() as connection:
            private_pins = [
                dict(row)
                for row in (
                    await connection.execute(
                        select(*retention_pins.primary_key).where(
                            retention_pins.c.owner_id.in_(identities(inventory["owners"]))
                        )
                    )
                ).mappings()
            ]
    while progress["phase"] != "catalog":
        previous_progress = json.dumps(progress, sort_keys=True)
        async with database.maintenance.reclaim_when_idle(), database.transaction() as transaction:
            connection = transaction.connection
            phase = progress["phase"]
            if phase == "pins":
                batch = private_pins[pin_offset : pin_offset + BATCH_SIZE]
                if batch:
                    await delete_rows(transaction, retention_pins, batch)
                    pin_offset += len(batch)
                else:
                    progress["phase"] = "events"
            elif phase == "events":
                offset = progress["event"]
                batch = inventory["event_ids"][offset : offset + BATCH_SIZE]
                if batch:
                    await connection.execute(delete(events).where(events.c.sequence.in_(batch)))
                    progress["event"] += len(batch)
                else:
                    progress["phase"] = "replays"
            elif phase == "replays":
                offset = progress["replay"]
                batch = inventory["owners"][offset : offset + 200]
                if batch:
                    await retire_replays(transaction, set(batch))
                    progress["replay"] += len(batch)
                else:
                    progress["phase"] = "tables"
            elif phase == "tables":
                index = progress["table"]
                if index == len(inventory["tables"]):
                    progress["phase"] = "bindings"
                else:
                    spec = inventory["tables"][index]
                    table = metadata.tables[spec["name"]]
                    scope = predicate(table, spec)
                    # Retired self-referencing trees may span batches; detach only their own edges.
                    for column in table.c:
                        if column.nullable and any(
                            fk.column.table is table for fk in column.foreign_keys
                        ):
                            await connection.execute(
                                update(table)
                                .where(scope, column.is_not(None))
                                .values({column.name: None})
                            )
                    if not await delete_batch(transaction, table, scope):
                        progress["table"] += 1
            elif phase == "bindings":
                if not await delete_batch(
                    transaction,
                    history.session_messages,
                    history.session_messages.c.session_id == identifier,
                ):
                    progress["phase"] = "messages"
            elif phase == "messages":
                offset = progress["message"]
                batch = inventory["message_ids"][offset : offset + 8]
                if batch:
                    deleted, shared = await purge_messages(
                        transaction, identifier, candidates=set(batch)
                    )
                    progress["result"]["deleted_messages"] += deleted
                    progress["result"]["retained_shared_messages"] += shared
                    progress["message"] += len(batch)
                else:
                    progress["phase"] = "finalize"
            elif phase == "finalize":
                turn_scope = history.turns.c.id.in_(identities(inventory["turn_ids"]))
                await connection.execute(
                    delete(history.turns).where(
                        turn_scope,
                        ~select(history.messages.c.id)
                        .where(history.messages.c.turn_id == history.turns.c.id)
                        .exists(),
                    )
                )
                await connection.execute(
                    update(history.turns)
                    .where(turn_scope)
                    .values(
                        input_json={"content_blocks": [], "attachments": []}, effective_run_id=None
                    )
                )
                configs = metadata.tables["zeek_config_snapshots"]
                runs = metadata.tables["zeek_runs"]
                await connection.execute(
                    delete(configs).where(
                        configs.c.id.in_(identities(inventory["config_ids"])),
                        ~select(runs.c.id)
                        .where(runs.c.config_snapshot_id == configs.c.id)
                        .exists(),
                    )
                )
                await connection.execute(
                    update(history.sessions)
                    .where(history.sessions.c.id == identifier)
                    .values(
                        title="Deleted session",
                        model_ref=None,
                        working_copy_id=None,
                        active_run_id=None,
                    )
                )
                progress["phase"] = "catalog"
            else:
                raise RuntimeError("Unknown private cleanup phase.")
            if json.dumps(progress, sort_keys=True) != previous_progress:
                await save_progress(transaction, job_id, progress)
        # Give pending interactive work an opportunity before requesting the next idle slot.
        await asyncio.sleep(0)
