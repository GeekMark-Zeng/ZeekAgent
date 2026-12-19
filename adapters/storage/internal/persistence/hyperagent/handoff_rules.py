"""Exact files designated by a local user's original coordination input."""

from collections.abc import Collection
from typing import cast

from pydantic import JsonValue
from sqlalchemy import delete, insert, or_, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_membership import (
    retained_dependency,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import file_rules
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import inputs
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_handoffs import HyperFileHandoff, HyperFileHandoffState
from zeekagent.domain.serialization import canonical_json, new_id

source, destination = workspaces.alias("file_source"), workspaces.alias("file_destination")
rule_rows = (
    select(
        file_rules,
        source.c.display_name.label("producer_name"),
        destination.c.display_name.label("recipient_name"),
    )
    .join(source, source.c.id == file_rules.c.producer_workspace_id)
    .join(destination, destination.c.id == file_rules.c.recipient_workspace_id)
)


async def record_rules(
    connection: AsyncConnection,
    objective: str,
    input_id: str,
    rules: list[HyperFileHandoff],
    now: str,
) -> None:
    if not rules:
        return
    endpoints = {
        workspace
        for rule in rules
        for workspace in (rule.producer_workspace_id, rule.recipient_workspace_id)
    }
    available = await connection.scalars(
        select(workspaces.c.id).where(
            workspaces.c.id.in_(endpoints),
            workspaces.c.archived_at.is_(None),
            workspaces.c.deleted_at.is_(None),
        )
    )
    if set(available) != endpoints:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Select registered, active workspaces for file delivery.",
            409,
        )
    await connection.execute(
        insert(file_rules),
        [
            dict(
                id=new_id("hrule"),
                objective_id=objective,
                input_id=input_id,
                ordinal=i,
                status="active",
                created_at=now,
                updated_at=now,
                **rule.model_dump(),
            )
            for i, rule in enumerate(rules)
        ],
    )


async def files_current(
    conn: AsyncConnection, source: str, expected: tuple[tuple[str, int], ...]
) -> bool:
    # Rules are created with the original input and can only be withdrawn afterwards.
    if not expected:
        return True
    f, u = file_rules.c, inputs.c
    decision = inputs.alias("planning_source")
    rows = await conn.execute(
        select(f.id, f.version)
        .select_from(
            file_rules.join(inputs, u.id == f.input_id).join(
                decision, decision.c.objective_id == f.objective_id
            )
        )
        .where(
            decision.c.id == source,
            u.objective_id == decision.c.objective_id,
            u.request_epoch == decision.c.request_epoch,
            u.input_revision <= decision.c.input_revision,
            u.input_revision >= restore_input_floor(decision.c.objective_id),
            f.status == "active",
        )
    )
    return set(rows.tuples()) == set(expected)


async def original_rules(
    connection: AsyncConnection, ids: Collection[str], *, active_only: bool = False
) -> dict[str, list[HyperFileHandoffState]]:
    if not ids:
        return {}
    selection = rule_rows.where(file_rules.c.input_id.in_(ids))
    if active_only:
        selection = selection.where(file_rules.c.status == "active")
    rows = await connection.execute(selection.order_by(file_rules.c.input_id, file_rules.c.ordinal))
    result: dict[str, list[HyperFileHandoffState]] = {}
    for row in rows.mappings():
        result.setdefault(row.input_id, []).append(
            HyperFileHandoffState.model_validate(
                {name: row[name] for name in HyperFileHandoffState.model_fields}
            )
        )
    return result


async def release_file_pins(connection: AsyncConnection, rule_ids: Collection[str]) -> None:
    if rule_ids:
        await connection.execute(
            delete(retention_pins).where(
                retention_pins.c.owner_kind == "hyper_file_rule",
                retention_pins.c.owner_id.in_(rule_ids),
            )
        )


async def supersede_rules(
    connection: AsyncConnection, objective: str, now: str, *, stale_for: int | None = None
) -> None:
    match = (file_rules.c.objective_id == objective) & (file_rules.c.status == "active")
    if stale_for is not None:
        match = (
            match
            & file_rules.c.input_id.in_(
                select(inputs.c.id).where(
                    inputs.c.objective_id == objective, inputs.c.input_revision < stale_for
                )
            )
            & retained_dependency(stale_for).is_(None)
        )
    ids = await connection.scalars(
        update(file_rules)
        .where(match)
        .values(status="superseded", version=file_rules.c.version + 1, updated_at=now)
        .returning(file_rules.c.id)
    )
    await release_file_pins(connection, ids.all())


async def designated_files(
    connection: AsyncConnection, input_id: str, *, workspace: str | None = None
) -> list[dict[str, str | None]]:
    query = (
        select(*(file_rules.c[name] for name in HyperFileHandoff.model_fields))
        .where(file_rules.c.input_id == input_id, file_rules.c.status == "active")
        .order_by(file_rules.c.ordinal)
    )
    if workspace is not None:
        query = query.where(
            or_(
                file_rules.c.producer_workspace_id == workspace,
                file_rules.c.recipient_workspace_id == workspace,
            )
        )
    rows = await connection.execute(query)
    return [dict(row) for row in rows.mappings()]


def planning_designations(rules: list[dict[str, str | None]]) -> str:
    if not rules:
        return ""
    return (
        "\nUser-designated file deliveries (workspace references are exact IDs; "
        "preserve each named result when declaring the dependency): "
        + canonical_json(cast(JsonValue, rules))
    )
