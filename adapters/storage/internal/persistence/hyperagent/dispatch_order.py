"""Choose a ready item by cycling objectives and workspaces from the last accepted dispatch."""

from collections.abc import AsyncIterator
from functools import lru_cache

from sqlalchemy import Integer, String, bindparam, func, literal_column, select, text
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, Select

from zeekagent.adapters.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.dispatch_candidates import (
    ready_candidate,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import (
    workspace_intake_paused,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    dependencies,
    dispatch_group_index,
    dispatch_rank_sql,
    dispatch_turn_indexes,
    objectives,
    ready_for_dispatch,
    work_items,
)

# Without an explicit index SQLite may sort the entire ready set even for LIMIT 1.
# Only schema constants are rendered here. Runtime cursor and scope values stay bound.
_ready_predicate = ready_for_dispatch.compile(
    compile_kwargs={"literal_binds": True, "include_table": False}
)
_members = (
    text(
        f"SELECT id, objective_id, workspace_id, ready_since, {dispatch_rank_sql} AS rank_ms "
        f"FROM zeek_hyper_work_items INDEXED BY {dispatch_group_index.name} "
        f"WHERE {_ready_predicate}"
    )
    .columns(
        id=String, objective_id=String, workspace_id=String, rank_ms=Integer, ready_since=String
    )
    .subquery("ready_member")
)
global_turn_index, objective_turn_index = dispatch_turn_indexes
_last_goal_sql = (
    f"SELECT objective_id FROM zeek_hyper_transitions INDEXED BY {global_turn_index.name} "
    "WHERE action='dispatch' AND status='accepted' ORDER BY updated_at DESC, id DESC LIMIT 1"
)
_last_workspace_sql = (
    f"SELECT w.workspace_id FROM zeek_hyper_transitions t INDEXED BY {objective_turn_index.name} "
    "JOIN zeek_hyper_work_items w ON w.id=t.scope_id AND w.objective_id=t.objective_id "
    "WHERE t.objective_id={goal} AND t.action='dispatch' AND t.status='accepted' "
    "ORDER BY t.updated_at DESC, t.id DESC LIMIT 1"
)
_last_goal = text(_last_goal_sql)
_last_workspace = text(_last_workspace_sql.format(goal=":goal"))
_goals = select(_members.c.objective_id)
_workspaces = select(_members.c.workspace_id)
has_ready_work = select(_members.c.id).limit(1)


def _next_key(
    scope: Select[tuple[str]], key: ColumnElement[str], after: ColumnElement[str]
) -> ColumnElement[str]:
    first = scope.order_by(key).limit(1)
    return func.coalesce(first.where(key > after).scalar_subquery(), first.scalar_subquery())


_goal = (
    select(
        _next_key(
            _goals, _members.c.objective_id, _last_goal.columns(id=String).scalar_subquery()
        ).label("id")
    )
    .cte("dispatch_goal")
    .prefix_with("MATERIALIZED")
)
_previous_workspace = (
    text(_last_workspace_sql.format(goal="dispatch_goal.id")).columns(id=String).scalar_subquery()
)
_group = (
    select(
        _goal.c.id.label("objective_id"),
        _next_key(
            _workspaces.where(_members.c.objective_id == _goal.c.id).correlate(_goal),
            _members.c.workspace_id,
            _previous_workspace,
        ).label("workspace_id"),
    )
    .where(_goal.c.id.is_not(None))
    .cte("dispatch_scope")
    .prefix_with("MATERIALIZED")
)
_first_scope = select(
    _group.c.objective_id, _group.c.workspace_id, workspace_intake_paused(_group.c.workspace_id)
)


async def _cycle(
    conn: AsyncConnection, scope: Select[tuple[str]], key: ColumnElement[str], previous: str | None
) -> AsyncIterator[str]:
    # Each seek skips all remaining members of the previous group. A single snapshot and
    # at most one wrap give a finite round even when new work arrives on another connection.
    ranges = ((previous, None), (None, previous)) if previous is not None else ((None, None),)
    for after, through in ranges:
        page = scope.where(key <= through) if through is not None else scope
        first = page.order_by(key).limit(1)
        while True:
            found = await conn.scalar(first.where(key > after) if after is not None else first)
            if found is None:
                break
            yield found
            after = found


@lru_cache(maxsize=2)
def _first_item(recovering: bool) -> Select[tuple[str, int, str, bool]]:
    pending = (
        select(dependencies.c.upstream_id)
        .where(dependencies.c.objective_id == bindparam("goal"), dependencies.c.status == "pending")
        .exists()
    )
    return (
        select(_members.c.id, _members.c.rank_ms, _members.c.ready_since, pending)
        .where(
            _members.c.objective_id == bindparam("goal"),
            _members.c.workspace_id == bindparam("workspace"),
            ready_candidate(recovering=recovering, owner=_members),
        )
        .order_by(_members.c.rank_ms, _members.c.ready_since, _members.c.id)
        .limit(1)
    )


@lru_cache(maxsize=2)
def _first_producer(recovering: bool) -> Select[tuple[str, int, str]]:
    consumer, workspace = work_items.alias("consumer"), workspaces.alias("consumer_space")
    producers = (
        select(dependencies.c.upstream_id)
        .select_from(
            dependencies.join(consumer, dependencies.c.downstream_id == consumer.c.id).join(
                workspace, workspace.c.id == consumer.c.workspace_id
            )
        )
        .where(
            dependencies.c.objective_id == bindparam("goal"),
            dependencies.c.status == "pending",
            consumer.c.objective_id == dependencies.c.objective_id,
            consumer.c.intent == "active",
            consumer.c.management_state == "managed",
            consumer.c.closure == "open",
            consumer.c.dispatch_state == "waiting_dependency",
            workspace.c.archived_at.is_(None),
            ~workspace_intake_paused(workspace.c.id),
            workspace.c.deleted_at.is_(None),
        )
        .distinct()
        .cte("pending_producers")
        .prefix_with("MATERIALIZED")
    )
    # Enumerate pending producers, not all unrelated ready peers. The outer item is looked up
    # by primary key. The original eligibility check still fences its own upstream dependencies.
    rank = literal_column(dispatch_rank_sql, type_=Integer).label("rank_ms")
    return (
        select(work_items.c.id, rank, work_items.c.ready_since)
        .select_from(producers.join(work_items, work_items.c.id == producers.c.upstream_id))
        .where(
            ready_for_dispatch,
            work_items.c.objective_id == bindparam("goal"),
            work_items.c.workspace_id == bindparam("workspace"),
            work_items.c.priority == 0,
            ready_candidate(recovering=recovering),
        )
        .order_by(rank, work_items.c.ready_since, work_items.c.id)
        .limit(1)
    )


async def _choose(conn: AsyncConnection, goal: str, workspace: str, recovering: bool) -> str | None:
    scope = {"goal": goal, "workspace": workspace}
    first = (await conn.execute(_first_item(recovering), scope)).tuples().first()
    if first is None:
        return None
    item, rank, since, has_pending = first
    if has_pending:
        producer = (await conn.execute(_first_producer(recovering), scope)).tuples().first()
        if producer is not None:
            peer, peer_rank, peer_since = producer
            if (peer_rank - 30_000, peer_since or "", peer) < (rank, since or "", item):
                return peer
    return item


async def next_dispatch(conn: AsyncConnection, *, recovering: bool) -> str | None:
    # Both cursor seeks and their wraparounds happen in one SQLite statement. Walk more
    # groups only when this group's apparent head has no eligible member in the snapshot.
    first = (await conn.execute(_first_scope)).first()
    if first is None:
        return None
    first_goal, first_workspace, paused = first
    if not paused:
        candidate = await _choose(conn, first_goal, first_workspace, recovering)
        if candidate is not None:
            return candidate
    last_goal = await conn.scalar(_last_goal)
    async for goal in _cycle(conn, _goals, _members.c.objective_id, last_goal):
        if (
            await conn.scalar(select(objectives.c.intent).where(objectives.c.id == goal))
            != "active"
        ):
            continue
        previous = await conn.scalar(_last_workspace, {"goal": goal})
        scope = _workspaces.where(_members.c.objective_id == goal)
        async for workspace in _cycle(conn, scope, _members.c.workspace_id, previous):
            if (goal, workspace) == (first_goal, first_workspace):
                continue
            live = select(workspaces.c.id).where(
                workspaces.c.id == workspace,
                workspaces.c.deleted_at.is_(None),
                workspaces.c.archived_at.is_(None),
                ~workspace_intake_paused(workspaces.c.id),
            )
            if await conn.scalar(live) is not None:
                candidate = await _choose(conn, goal, workspace, recovering)
                if candidate is not None:
                    return candidate
    return None
