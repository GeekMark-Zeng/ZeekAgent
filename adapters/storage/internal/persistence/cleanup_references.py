"""Project only candidate identities through retained JSON and catalog reference graphs."""

import json
from collections import deque
from typing import Any

from sqlalchemy import JSON, Table, func, or_, select, true
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import Select

from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import publications
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    notifications,
    source_spans,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.lifecycle_records import strings
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.adapters.storage.internal.persistence.tables import events, idempotency, metadata
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots


def identities(values: set[str] | list[str]) -> Select[Any]:
    source = func.json_each(json.dumps(sorted(values))).table_valued("value")
    return select(source.c.value)


async def catalog_candidates(
    connection: AsyncConnection, references: set[str], owners: set[str]
) -> tuple[list[str], list[str]]:
    origin = func.json_tree(artifacts.c.snapshot_json, "$.origin").table_valued("value", "type")
    candidates = list(
        await connection.scalars(
            select(artifacts.c.id).where(
                or_(
                    artifacts.c.id.in_(identities(references)),
                    select(origin.c.value)
                    .where(
                        origin.c.type == "text",
                        origin.c.value.in_(identities(owners)),
                    )
                    .exists(),
                )
            )
        )
    )
    snapshots = set(
        await connection.scalars(
            select(file_snapshots.c.id).where(file_snapshots.c.id.in_(identities(references)))
        )
    )
    snapshots.update(
        value
        for value in await connection.scalars(
            select(artifacts.c.snapshot_json["origin"]["snapshot_id"].as_string()).where(
                artifacts.c.id.in_(identities(candidates))
            )
        )
        if value is not None
    )
    return candidates, sorted(snapshots)


async def retained_values(connection: AsyncConnection, candidates: set[str]) -> set[str]:
    """Keep exact matching references, without materializing unrelated history or catalog JSON."""
    if not candidates:
        return set()
    roots: set[str] = set()
    targets = identities(candidates)
    for table in metadata.sorted_tables:
        # Coordinator receipts reference their native owners. A live handoff has an
        # explicit pin; historical source IDs must not retain retired private files.
        if table in {
            artifacts,
            file_snapshots,
            events,
            idempotency,
            publications,
            source_spans,
            notifications,
        }:
            continue
        for column in table.c:
            if isinstance(column.type, JSON):
                tree = func.json_tree(column).table_valued("value", "type")
                query = (
                    select(tree.c.value)
                    .select_from(table.join(tree, true()))
                    .where(
                        tree.c.type == "text",
                        tree.c.value.in_(targets),
                    )
                )
            elif column.name in {
                "snapshot_id",
                "artifact_id",
                "target_id",
                "source_snapshot_id",
                "base_snapshot_id",
            }:
                query = select(column).where(column.in_(targets))
            else:
                continue
            if table is retention_pins:
                query = query.where(retention_pins.c.owner_kind != "snapshot")
            if table is jobs:
                query = query.where(jobs.c.kind != "session_delete")
            roots.update(await connection.scalars(query.distinct()))
    return roots


async def unshared_catalog_rows(
    connection: AsyncConnection, artifact_ids: list[str], snapshot_ids: list[str]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    catalogs: dict[Table, list[dict[str, Any]]] = {}
    for table, identifiers in ((artifacts, artifact_ids), (file_snapshots, snapshot_ids)):
        catalogs[table] = (
            [
                dict(row)
                for row in (
                    await connection.execute(
                        select(table).where(table.c.id.in_(identities(identifiers)))
                    )
                ).mappings()
            ]
            if identifiers
            else []
        )
    nodes = {row["id"]: row for rows in catalogs.values() for row in rows}
    if not nodes:
        return [], []
    targets = identities(set(nodes))
    kept = await retained_values(connection, set(nodes))
    for table in catalogs:
        tree = func.json_tree(table.c.snapshot_json).table_valued("value", "type")
        kept.update(
            await connection.scalars(
                select(tree.c.value)
                .select_from(table.join(tree, true()))
                .where(
                    table.c.id.not_in(targets),
                    tree.c.type == "text",
                    tree.c.value.in_(targets),
                )
                .distinct()
            )
        )
    links = {
        identifier: strings(row["snapshot_json"]) & nodes.keys()
        for identifier, row in nodes.items()
    }
    pins = await connection.execute(
        select(retention_pins.c.owner_id, retention_pins.c.target_id).where(
            retention_pins.c.owner_kind == "snapshot",
            or_(retention_pins.c.owner_id.in_(targets), retention_pins.c.target_id.in_(targets)),
        )
    )
    for owner, target in pins:
        if owner in nodes:
            links[owner].add(target)
        else:
            kept.add(target)
    queue = deque(kept)
    while queue:
        for target in links.get(queue.popleft(), set()):
            if target not in kept:
                kept.add(target)
                queue.append(target)
    return (
        [row for row in catalogs[artifacts] if row["id"] not in kept],
        [row for row in catalogs[file_snapshots] if row["id"] not in kept],
    )
