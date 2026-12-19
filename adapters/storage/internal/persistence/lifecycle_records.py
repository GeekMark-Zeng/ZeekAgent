"""Discover dependent records without following references into another session."""

from typing import Any

from pydantic import JsonValue
from sqlalchemy import Table, delete, func, or_, select, tuple_, update
from sqlalchemy.sql.elements import ColumnElement

from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.development_processes import (
    reap_run_reservations,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import COORDINATION_TABLES
from zeekagent.adapters.storage.internal.persistence.tables import (
    list_snapshot_items,
    list_snapshots,
    metadata,
    page_cursors,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError

Rows = dict[str, list[dict[str, Any]]]
COORDINATION_TABLE_NAMES = frozenset(table.name for table in COORDINATION_TABLES)
EXCLUDED = {
    *COORDINATION_TABLE_NAMES,
    "zeek_workspaces",
    "zeek_sessions",
    "zeek_artifacts",
    "zeek_snapshots",
    "zeek_messages",
    "zeek_message_versions",
    "zeek_session_messages",
    "zeek_idempotency",
    "zeek_events",
    "zeek_retention_pins",
}


def strings(value: Any) -> set[str]:
    if isinstance(value, str):
        return {value}
    if isinstance(value, dict):
        return set().union(*(strings(item) for item in value.values()))
    if isinstance(value, (list, tuple)):
        return set().union(*(strings(item) for item in value))
    return set()


def identity(table: Table, row: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(row[c.name] for c in table.primary_key)


async def owned_records(
    transaction: Transaction, session_ids: list[str], *, reap: bool = True
) -> Rows:
    if reap:
        await reap_run_reservations(transaction.connection)
    records: Rows = {sessions.name: [{"id": value} for value in session_ids]}
    private_tables = [table for table in metadata.sorted_tables if table.name not in EXCLUDED]
    changed = True
    while changed:
        changed = False
        for table in private_tables:
            conditions: list[ColumnElement[bool]] = []
            for column in table.c:
                if column.name in {"session_id", "source_session_id"}:
                    conditions.append(column.in_(session_ids))
                if column.name == "development_id":
                    developments = {row["id"] for row in records.get("zeek_developments", [])}
                    developments.update("run:" + row["id"] for row in records.get("zeek_runs", []))
                    conditions.append(column.in_(developments))
            for constraint in table.foreign_key_constraints:
                if constraint.referred_table is sessions:
                    continue
                parents = records.get(constraint.referred_table.name, [])
                elements = constraint.elements
                values = {
                    tuple(row[fk.column.name] for fk in elements)
                    for row in parents
                    if all(fk.column.name in row for fk in elements)
                }
                if values:
                    if len(elements) == 1:
                        conditions.append(elements[0].parent.in_([key[0] for key in values]))
                    else:
                        conditions.append(tuple_(*(fk.parent for fk in elements)).in_(values))
            if table.name == "zeek_jobs":
                tree = func.json_tree(table.c.payload_json).table_valued("key", "value")
                conditions.append(
                    select(tree.c.value)
                    .where(
                        tree.c.key.in_(["session_id", "source_session_id"]),
                        tree.c.value.in_(session_ids),
                    )
                    .exists()
                )
                conditions.append(table.c.payload_json["session_id"].as_string().in_(session_ids))
                conditions.append(
                    table.c.payload_json["source_session_id"].as_string().in_(session_ids)
                )
                copies = records.get("zeek_working_copies", [])
                if copies:
                    conditions.append(
                        table.c.payload_json["working_copy_id"]
                        .as_string()
                        .in_([r["id"] for r in copies])
                    )
            if table.name == "zeek_grants":
                conditions.append((table.c.scope == "session") & table.c.scope_id.in_(session_ids))
            if not conditions:
                continue
            rows = [
                dict(row)
                for row in (
                    await transaction.connection.execute(select(table).where(or_(*conditions)))
                ).mappings()
            ]
            if len(rows) != len(records.get(table.name, [])):
                records[table.name] = rows
                changed = True
    return records


def deletion_blockers(records: Rows, *, excluded_job: str | None = None) -> list[JsonValue]:
    busy: list[JsonValue] = []
    seen: set[tuple[str, str, str]] = set()

    def block(kind: str, identifier: str, status: str) -> None:
        identity = (kind, identifier, status)
        if identity not in seen:
            seen.add(identity)
            busy.append({"kind": kind, "id": identifier, "status": status})

    for row in records.get("zeek_development_file_reservations", []):
        block("development", row["development_id"], "reserved_files")
    for row in records.get("zeek_development_executions", []):
        if row["status"] in {"queued", "active"}:
            execution_status = row.get("run_status")
            block(
                "development",
                row["development_id"],
                execution_status if isinstance(execution_status, str) else row["status"],
            )
    for row in records.get("zeek_agent_tasks", []):
        status = row.get("status", row.get("snapshot_json", {}).get("status"))
        if isinstance(status, str) and status in {"queued", "running", "cancelling", "unknown"}:
            block("agent_task", row["id"], status)
    for row in records.get("zeek_agent_task_leases", []):
        if row["owner"] is not None:
            block("agent_task", row["task_id"], "active_worker")
    for row in records.get("zeek_development_file_ownership", []):
        if row["active"]:
            block("agent_task", row["task_id"], "active_lease")
    for row in records.get("zeek_runs", []):
        if row["status"] not in {"succeeded", "failed", "cancelled"}:
            block("run", row["id"], row["status"])
    for row in records.get("zeek_jobs", []):
        if row["id"] != excluded_job and row["status"] not in {"succeeded", "failed", "cancelled"}:
            block("job", row["id"], row["status"])
    for row in records.get("zeek_operations", []):
        if row["status"] in {"running", "unknown"}:
            block("operation", row["id"], row["status"])
    for table_name, terminal in (
        ("zeek_processes", {"exited", "failed"}),
        ("zeek_mcp_connections", {"disconnected", "failed"}),
    ):
        for row in records.get(table_name, []):
            if row["status"] not in terminal:
                block(table_name.removeprefix("zeek_"), row["id"], row["status"])
    return busy


def require_idle(records: Rows, *, excluded_job: str | None = None) -> None:
    busy = deletion_blockers(records, excluded_job=excluded_job)
    if busy:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Finish or cancel active work and reconcile uncertain operations before deletion.",
            409,
            details={"blocking_resources": busy},
        )


async def invalidate_pages(transaction: Transaction) -> None:
    for table in (page_cursors, list_snapshot_items, list_snapshots):
        await transaction.connection.execute(delete(table))


async def delete_rows(transaction: Transaction, table: Table, rows: list[dict[str, Any]]) -> None:
    columns = list(table.primary_key)
    for offset in range(0, len(rows), 200):
        await transaction.connection.execute(
            delete(table).where(
                tuple_(*columns).in_([identity(table, r) for r in rows[offset : offset + 200]])
            )
        )


async def retire_replays(transaction: Transaction, identifiers: set[str]) -> None:
    from zeekagent.adapters.storage.internal.persistence.tables import idempotency

    values = sorted(identifiers)
    tree = func.json_tree(idempotency.c.response_json).table_valued("value")
    for offset in range(0, len(values), 200):
        batch = values[offset : offset + 200]
        await transaction.connection.execute(
            update(idempotency)
            .where(
                idempotency.c.method != "DELETE",
                or_(
                    select(tree.c.value).where(tree.c.value.in_(batch)).exists(),
                    *(func.instr(idempotency.c.normalized_path, value) > 0 for value in batch),
                ),
            )
            .values(
                response_json={
                    "status_code": 200,
                    "body": {"deleted_resource": True},
                    "headers": {},
                }
            )
        )
