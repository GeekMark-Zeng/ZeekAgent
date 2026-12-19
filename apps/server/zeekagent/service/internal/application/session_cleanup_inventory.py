"""Capture a bounded durable inventory before reclaiming an already tombstoned session."""

import json
from typing import TYPE_CHECKING, Any

from sqlalchemy import Table, func, or_, select, update
from sqlalchemy.sql.elements import ColumnElement

from zeekagent.adapters.storage.api import conversation_tables as history
from zeekagent.adapters.storage.api.cleanup_references import catalog_candidates, identities
from zeekagent.adapters.storage.api.hyperagent import (
    hold_incomplete_dispatch_history,
    retire_session_bindings,
)
from zeekagent.adapters.storage.api.job_tables import jobs
from zeekagent.adapters.storage.api.jobs import JobLease
from zeekagent.adapters.storage.api.lifecycle_admission import deletion_records
from zeekagent.adapters.storage.api.lifecycle_records import (
    COORDINATION_TABLE_NAMES,
    owned_records,
    require_idle,
    strings,
)
from zeekagent.adapters.storage.api.tables import events, metadata
from zeekagent.adapters.storage.api.transactions import Transaction
from zeekagent.domain.jobs import SessionDeleteJobResult

if TYPE_CHECKING:
    from zeekagent.service.internal.application.resource_lifecycle import ResourceLifecycle


def predicate(table: Table, spec: dict[str, Any]) -> ColumnElement[bool]:
    if "keys" in spec:
        keys = spec["keys"]
        columns = list(table.primary_key)
        if len(columns) == 1:
            return columns[0].in_(identities([row[0] for row in keys]))
        from sqlalchemy import tuple_

        values = func.json_each(json.dumps(keys)).table_valued("value")
        return tuple_(*columns).in_(
            select(
                *[func.json_extract(values.c.value, f"$[{index}]") for index in range(len(columns))]
            )
        )
    return or_(*(table.c[name].in_(identities(values)) for name, values in spec["scope"].items()))


async def save_progress(transaction: Transaction, job_id: str, progress: dict[str, Any]) -> None:
    await transaction.connection.execute(
        update(jobs)
        .where(jobs.c.id == job_id)
        .values(
            payload_json=func.json_set(
                jobs.c.payload_json, "$.cleanup_inventory.progress", func.json(json.dumps(progress))
            )
        )
    )


def includes_coordination(inventory: dict[str, Any]) -> bool:
    return any(spec["name"] in COORDINATION_TABLE_NAMES for spec in inventory["tables"])


def proven_private_owners(legacy: dict[str, Any]) -> set[str]:
    # Native tables have no foreign keys to the global coordinator. Keep their exact
    # identities even when a previous cleanup batch already removed the native row.
    owners = {legacy["session_id"], *legacy["turn_ids"]}
    for spec in legacy["tables"]:
        if spec["name"] in COORDINATION_TABLE_NAMES:
            continue
        table = metadata.tables[spec["name"]]
        if list(table.primary_key.columns.keys()) == ["id"]:
            ids = {key[0] for key in spec.get("keys", []) if isinstance(key[0], str)}
            owners.update(ids)
            if table.name == "zeek_runs":
                owners.update("run:" + identifier for identifier in ids)
        owners.update(spec.get("scope", {}).get("development_id", []))
    return owners


async def discover_inventory(service: "ResourceLifecycle", lease: JobLease) -> dict[str, Any]:
    while True:
        inventory = await capture_inventory(service, lease)
        if inventory is not None:
            return inventory


async def capture_inventory(service: "ResourceLifecycle", lease: JobLease) -> dict[str, Any] | None:
    identifier = str(lease.payload["session_id"])
    async with (
        service.database.maintenance.use(control=True),
        service.database.engine.connect() as connection,
    ):
        payload = await connection.scalar(
            select(jobs.c.payload_json).where(jobs.c.id == lease.job.id)
        )
        assert isinstance(payload, dict)
        legacy = payload.get("cleanup_inventory")
        if legacy is not None and not includes_coordination(legacy):
            return dict(legacy)
        # Deletion admission has already fenced this session against new execution and input.
        records = await owned_records(Transaction(connection), [identifier], reap=False)
        require_idle(records, excluded_job=lease.job.id)
        records[jobs.name] = [
            row for row in records.get(jobs.name, []) if row["id"] != lease.job.id
        ]
        owners = proven_private_owners(legacy) if legacy else {identifier}
        for rows in records.values():
            owners.update(row["id"] for row in rows if "id" in row)
            owners.update(row["development_id"] for row in rows if row.get("development_id"))
        references = strings(records)
        message_ids = set(
            await connection.scalars(
                select(history.messages.c.id).where(
                    history.messages.c.owner_session_id == identifier,
                )
            )
        )
        message_ids.update(
            await connection.scalars(
                select(history.session_messages.c.message_id).where(
                    history.session_messages.c.session_id == identifier,
                )
            )
        )
        async for value in await connection.stream_scalars(
            select(history.message_versions.c.snapshot_json).where(
                history.message_versions.c.message_id.in_(identities(message_ids)),
            )
        ):
            references.update(strings(value))
        artifact_ids, snapshot_ids = await catalog_candidates(connection, references, owners)
        run_ids = [row["id"] for row in records.get("zeek_runs", [])]
        job_ids = [row["id"] for row in records.get(jobs.name, [])]
        event_ids = list(
            await connection.scalars(
                select(events.c.sequence)
                .where(
                    (events.c.session_id == identifier)
                    | events.c.run_id.in_(identities(run_ids))
                    | events.c.job_id.in_(identities(job_ids)),
                    events.c.type != "configuration.changed",
                )
                .order_by(events.c.sequence)
            )
        )
        tables: list[dict[str, Any]] = []
        for table in reversed(metadata.sorted_tables):
            if table.name in {history.sessions.name, history.turns.name}:
                continue
            rows = records.get(table.name, [])
            if not rows:
                continue
            constraints = table.foreign_key_constraints
            if (
                "id" in table.c
                or not constraints
                or any(len(fk.elements) > 1 for fk in constraints)
            ):
                tables.append(
                    {
                        "name": table.name,
                        "keys": [
                            [row[column.name] for column in table.primary_key] for row in rows
                        ],
                    }
                )
                continue
            # Large leaf tables use parent identities, not one journal entry per streamed chunk.
            scope: dict[str, list[Any]] = {}
            for column in table.c:
                if column.name in {"session_id", "source_session_id"}:
                    scope[column.name] = [identifier]
                if column.name == "development_id":
                    scope[column.name] = sorted(
                        {row["id"] for row in records.get("zeek_developments", [])}
                        | {"run:" + row["id"] for row in records.get("zeek_runs", [])}
                    )
                for fk in column.foreign_keys:
                    values = {
                        row[fk.column.name]
                        for row in records.get(fk.column.table.name, [])
                        if fk.column.name in row
                    }
                    if values:
                        scope[column.name] = sorted(set(scope.get(column.name, [])) | values)
            if not scope:
                raise RuntimeError(f"Cleanup has no ownership predicate for {table.name}.")
            tables.append({"name": table.name, "scope": scope})
        inventory = {
            "version": 3,
            "session_id": identifier,
            "owners": sorted(owners),
            "tables": tables,
            "event_ids": event_ids,
            "message_ids": sorted(message_ids),
            "turn_ids": [row["id"] for row in records.get(history.turns.name, [])],
            "config_ids": sorted(
                {row["config_snapshot_id"] for row in records.get("zeek_runs", [])}
            ),
            "artifact_ids": artifact_ids,
            "snapshot_ids": snapshot_ids,
            "threads": [
                *[row["thread_id"] for row in records.get("zeek_graph_threads", [])],
                *["agent-task:" + row["id"] for row in records.get("zeek_agent_tasks", [])],
            ],
            "task_caches": [row["id"] for row in records.get("zeek_agent_tasks", [])],
            "progress": {
                "phase": "pins",
                "table": 0,
                "message": 0,
                "replay": 0,
                "event": 0,
                "result": SessionDeleteJobResult(
                    session_id=identifier,
                    deleted_working_copies=len(records.get("zeek_working_copies", [])),
                ).model_dump(mode="json"),
            },
        }
        if legacy:
            # Keep committed batch counts and native cleanup targets. Recompute catalog
            # candidates and pin/replay owners from private sources only.
            original = legacy["tables"]
            cursor = legacy["progress"]["table"]
            inventory["tables"] = [s for s in original if s["name"] not in COORDINATION_TABLE_NAMES]
            inventory["progress"] = {
                **legacy["progress"],
                "table": sum(s["name"] not in COORDINATION_TABLE_NAMES for s in original[:cursor]),
                "replay": 0,
            }
            for key in (
                "turn_ids",
                "config_ids",
                "threads",
                "event_ids",
                "message_ids",
                "task_caches",
            ):
                inventory[key] = legacy[key]
    async with (
        service.database.maintenance.reclaim_when_idle(),
        service.database.transaction() as transaction,
    ):
        # Recheck ownership at the journal commit, after the read-only inventory walk.
        require_idle(
            await deletion_records(transaction.connection, [identifier]), excluded_job=lease.job.id
        )
        current = await transaction.connection.scalar(
            select(jobs.c.payload_json).where(jobs.c.id == lease.job.id)
        )
        assert isinstance(current, dict)
        if current.get("cleanup_inventory") != legacy:
            return None
        if legacy and legacy["progress"]["phase"] not in {"pins", "events", "replays"}:
            attempted = legacy["tables"][: legacy["progress"]["table"] + 1]
            if any(spec["name"] in COORDINATION_TABLE_NAMES for spec in attempted):
                await hold_incomplete_dispatch_history(transaction)
        # Handles tombstones accepted by earlier releases before this retirement step existed.
        await retire_session_bindings(transaction, [identifier])
        await transaction.connection.execute(
            update(jobs)
            .where(jobs.c.id == lease.job.id)
            .values(
                payload_json={**current, "cleanup_inventory": inventory},
            )
        )
    return inventory
