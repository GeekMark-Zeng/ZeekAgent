"""Apply source routing restrictions to actual reads and the conversation that retains them."""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, cast

from pydantic import JsonValue
from sqlalchemy import case, literal, or_, select, true
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import Select

from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    messages,
    session_messages,
    sessions,
)
from zeekagent.modules.storage.internal.persistence.development_history import task_turn_filter
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_matching import (
    work_item_files,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_tables import consumptions
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_validity import valid_grants
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    source_model_routes,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import run_grants
from zeekagent.modules.storage.internal.persistence.run_tables import config_snapshots, runs


def conversation_reads(session_id: str, run_id: str) -> Select[tuple[Any]]:
    snapshot = config_snapshots.c.snapshot_json
    development = snapshot["development_id"].as_string()
    scoped = snapshot["execution_limit"]["development_history_only"].as_boolean()
    scope = (
        select(
            snapshot["context_epoch"].as_integer().label("epoch"),
            case((scoped, development)).label("development"),
        )
        .join(runs, runs.c.config_snapshot_id == config_snapshots.c.id)
        .where(runs.c.id == run_id, runs.c.session_id == session_id)
        .cte("handoff_history_scope")
    )
    # The receiving Run is fixed. Build its owned-turn set once per request, even for long sessions.
    owned_development = select(scope.c.development).correlate(None).scalar_subquery()
    visible_turns = (
        select(messages.c.turn_id)
        .select_from(
            session_messages.join(messages, messages.c.id == session_messages.c.message_id).join(
                scope, scope.c.epoch == session_messages.c.context_epoch
            )
        )
        .where(
            session_messages.c.session_id == session_id,
            case(
                (scope.c.development.is_(None), true()),
                else_=task_turn_filter(owned_development, owned_only=True),
            ),
        )
    )
    return select(consumptions.c.handoff_id).where(
        or_(consumptions.c.run_id == run_id, consumptions.c.turn_id.in_(visible_turns))
    )


async def has_file_history(connection: AsyncConnection, session_id: str, run_id: str) -> bool:
    if not await connection.scalar(select(literal(1)).select_from(consumptions).limit(1)):
        return False
    return await visible_file_history(connection, session_id, run_id)


async def needs_source_routing(connection: AsyncConnection, session_id: str, run_id: str) -> bool:
    # Most private Runs have neither source. Probe both in one trip without scanning history.
    adopted, any_files = (
        await connection.execute(
            select(
                select(run_grants.c.run_id).where(run_grants.c.run_id == run_id).exists(),
                select(consumptions.c.id).exists(),
            )
        )
    ).one()
    return bool(
        adopted or (any_files and await visible_file_history(connection, session_id, run_id))
    )


async def visible_file_history(connection: AsyncConnection, session_id: str, run_id: str) -> bool:
    direct = select(consumptions.c.id).where(consumptions.c.session_id == session_id).exists()
    if not await connection.scalar(
        select(sessions.c.id).where(
            sessions.c.id == session_id, or_(sessions.c.parent_session_id.is_not(None), direct)
        )
    ):
        return False
    return bool(await connection.scalar(conversation_reads(session_id, run_id).limit(1)))


def restrict_routes(prior: dict[str, str] | None, allowed: Mapping[str, str]) -> dict[str, str]:
    if prior is None:
        return dict(allowed)
    return {key: value for key, value in prior.items() if allowed.get(key) == value}


@dataclass(frozen=True)
class DispatchFiles:
    routes: dict[str, str]
    instructions: str
    requires_tools: bool


async def dispatch_files(
    connection: AsyncConnection, item: str, workspace: str, input_id: str, mandate_id: str
) -> DispatchFiles:
    routes = await source_model_routes(connection, mandate_id)
    if not routes:
        return DispatchFiles(routes, "", False)
    notes = ""
    rules = await work_item_files(connection, item, workspace, input_id)
    if not rules:
        return DispatchFiles(routes, notes, False)
    outgoing = [r for r in rules if r["producer_workspace_id"] == workspace]
    incoming = []
    if any(r["recipient_workspace_id"] == workspace for r in rules):
        rows = await connection.execute(
            select(
                valid_grants.c.path,
                valid_grants.c.purpose,
                valid_grants.c.allowed_model_routes,
                valid_grants.c.id,
            )
            .where(valid_grants.c.recipient_item_id == item)
            .order_by(valid_grants.c.id)
        )
        for row in rows:
            routes = restrict_routes(routes, row.allowed_model_routes)
            incoming.append({"id": row.id, "path": row.path, "purpose": row.purpose})
    if outgoing:
        notes += "\nUser-designated outputs from this workspace: " + canonical_json(
            cast(JsonValue, outgoing)
        )
    if incoming:
        notes += (
            "\nRead the required immutable files with list_handoffs and read_handoff: "
            + canonical_json(cast(JsonValue, incoming))
        )
    return DispatchFiles(routes, notes, True)


async def routes_for_files(
    connection: AsyncConnection,
    session_id: str,
    run_id: str,
    allowed: dict[str, str] | None,
    additional: str | None = None,
) -> dict[str, str] | None:
    if additional is None and not await has_file_history(connection, session_id, run_id):
        return allowed
    reads = conversation_reads(session_id, run_id)
    requested = (reads.union(select(literal(additional))) if additional else reads.distinct()).cte(
        "requested_file_handoffs"
    )
    # SQLite may materialize the right side of a left join. Restrict that work to
    # the files in this conversation while retaining a NULL row for every revoked grant.
    grants = (
        select(valid_grants.c.id, valid_grants.c.mandate_id, valid_grants.c.allowed_model_routes)
        .where(valid_grants.c.id.in_(select(requested.c.handoff_id)))
        .subquery()
    )
    rows = await connection.execute(
        select(grants.c.mandate_id, grants.c.allowed_model_routes)
        .select_from(requested.outerjoin(grants, grants.c.id == requested.c.handoff_id))
        .distinct()
    )
    mandates: set[str] = set()
    for mandate, frozen in rows:
        if mandate is None or not isinstance(frozen, dict):
            return {}
        allowed = restrict_routes(allowed, frozen)
        mandates.add(mandate)
    for mandate in mandates:
        allowed = restrict_routes(allowed, await source_model_routes(connection, mandate))
    return allowed
