"""Use the same eligibility predicates for a read probe and the atomic worker claim."""

from collections.abc import Awaitable, Callable
from typing import Literal, NamedTuple

from sqlalchemy import and_, bindparam, or_, select
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.continuation_tables import run_continuations
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, turns
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies
from zeekagent.adapters.storage.internal.persistence.workspace_access import workspace_has_owner

ClaimClass = Literal["any", "foreground", "managed"]
ClaimGate = Callable[[AsyncConnection, ClaimClass], Awaitable[ColumnElement[bool] | None]]


class UnattendedRun(NamedTuple):
    id: str
    generation: int
    interrupted: bool


async def unattended_runs(
    connection: AsyncConnection, owner: str, active: tuple[str, ...]
) -> list[UnattendedRun]:
    """Exclude live workers, other dispatchers and legitimate parent waits."""
    c = runs.c
    rows = await connection.execute(
        select(c.id, c.generation, c.worker_owner).where(
            c.id.not_in(active),
            or_(
                and_(c.status == "cancelling", c.worker_owner.is_(None)),
                and_(c.status.in_(("running", "cancelling")), c.worker_owner == owner),
            ),
        )
    )
    return [UnattendedRun(row.id, row.generation, row.worker_owner == owner) for row in rows]


_binding = working_copies.alias("session_copy")
_older_run, _older_turn = runs.alias("older_run"), turns.alias("older_turn")
_prior_turn_waiting = (
    select(_older_run.c.id)
    .join(_older_turn, _older_turn.c.id == _older_run.c.turn_id)
    .where(
        _older_run.c.session_id == runs.c.session_id,
        _older_run.c.status == "queued",
        _older_turn.c.ordinal < turns.c.ordinal,
    )
    .exists()
)
_session_queue = runs.join(sessions, sessions.c.id == runs.c.session_id).outerjoin(
    _binding, _binding.c.session_id == sessions.c.id
)
_available = and_(
    runs.c.id.not_in(bindparam("excluded", expanding=True)),
    sessions.c.archived_at.is_(None),
    sessions.c.deleted_at.is_(None),
    or_(
        sessions.c.working_copy_id.is_(None),
        and_(
            _binding.c.id == sessions.c.working_copy_id,
            _binding.c.status == "ready",
            _binding.c.capture_job_id.is_(None),
        ),
    ),
)
_queued = (
    select(runs)
    .select_from(_session_queue.join(turns, turns.c.id == runs.c.turn_id))
    .where(
        _available,
        runs.c.status == "queued",
        sessions.c.active_run_id.is_(None),
        ~_prior_turn_waiting,
        or_(
            _binding.c.id.is_(None),
            ~workspace_has_owner(_binding.c.workspace_id, binding_id=_binding.c.id),
        ),
    )
)
_wakeup = run_continuations.c.payload["internal_task_wakeup"].as_boolean()
_resumable = (
    select(runs, _wakeup.label("internal_wakeup"))
    .select_from(_session_queue.join(run_continuations, run_continuations.c.run_id == runs.c.id))
    .where(
        _available,
        run_continuations.c.status == "queued",
        sessions.c.active_run_id == runs.c.id,
        or_(
            runs.c.status.in_(("paused", "recovery_required", "waiting_input", "waiting_approval")),
            and_(
                runs.c.status == "running",
                runs.c.snapshot_json["awaiting_children"].as_boolean().is_(True),
                _wakeup.is_(True),
            ),
        ),
    )
)

NEXT_RUN = _queued.order_by(turns.c.created_at, turns.c.ordinal, runs.c.id).limit(1)
NEXT_CONTINUATIONS = _resumable.order_by(runs.c.created_at, runs.c.id).limit(100)
_HAS_WORK = select(
    _queued.with_only_columns(runs.c.id).exists(),
    _resumable.with_only_columns(runs.c.id).exists(),
)


def native_claim_candidate(kind: Literal["queued", "continuation"]) -> ColumnElement[bool]:
    """Check one displayed Run against the same copy, session and turn gates used for pickup."""
    queue = _queued if kind == "queued" else _resumable
    candidates = queue.with_only_columns(runs.c.id).params(excluded=()).correlate(None).subquery()
    return select(candidates.c.id).where(candidates.c.id == runs.c.id).correlate(runs).exists()


async def pending_run_queues(
    connection: AsyncConnection,
    excluded: tuple[str, ...],
    allowed: ColumnElement[bool] | None = None,
) -> tuple[bool, bool]:
    query = (
        _HAS_WORK
        if allowed is None
        else select(
            _queued.with_only_columns(runs.c.id).where(allowed).exists(),
            _resumable.with_only_columns(runs.c.id).where(allowed).exists(),
        )
    )
    queued, resume = (await connection.execute(query, {"excluded": excluded})).one()
    return queued, resume


async def recovery_run_ids(connection: AsyncConnection) -> list[str]:
    return list(
        await connection.scalars(select(runs.c.id).where(runs.c.status == "recovery_required"))
    )
