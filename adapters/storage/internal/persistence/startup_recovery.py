"""Durable, indexed work tickets for one service's ordinary startup reconciliation."""

from collections.abc import Collection, Sequence

from pydantic import ValidationError
from sqlalchemy import String, and_, column, delete, func, literal, or_, select, table, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.continuation_tables import run_continuations
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.restore_guard import pending_restored_runs
from zeekagent.adapters.storage.internal.persistence.run_queue import ClaimClass, ClaimGate
from zeekagent.adapters.storage.internal.persistence.run_repository import run_row, transition
from zeekagent.adapters.storage.internal.persistence.run_tables import (
    config_snapshots,
    run_questions,
    runs,
)
from zeekagent.adapters.storage.internal.persistence.tables import service_meta
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_objectives import StartupRecoveryProgress
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.runs import CheckpointRef, Run

# These short-lived service-owned rows contain only a run generation. Their presence denies
# a claim. A restored copy or an interrupted sweep can never confer rights through a ticket.
PREFIX = "startup/run/"
_range = and_(service_meta.c.key >= PREFIX, service_meta.c.key < "startup/run0")
_waiting = ("recovery_required", "waiting_input", "waiting_approval")
_id = func.substr(service_meta.c.key, len(PREFIX) + 1)
_bound = service_meta.outerjoin(runs, runs.c.id == _id)


def pending_startup(run: ColumnElement[str]) -> ColumnElement[bool]:
    ticket = service_meta.alias("startup_ticket")
    return (
        select(ticket.c.key)
        .where(ticket.c.key == literal(PREFIX) + run)
        .correlate_except(ticket)
        .exists()
    )


def workspace_reconciled(workspace: ColumnElement[str]) -> ColumnElement[bool]:
    owner = sessions.alias("startup_session")
    return (
        ~select(owner.c.id)
        .where(
            owner.c.workspace_id == workspace,
            owner.c.active_run_id.is_not(None),
            pending_startup(owner.c.active_run_id),
        )
        .correlate_except(owner)
        .exists()
    )


async def startup_claim_permission(
    database: Database, gate: ClaimGate | None, conn: AsyncConnection, kind: ClaimClass
) -> ColumnElement[bool] | None:
    allowed = await gate(conn, kind) if gate else None
    progress = database.startup_recovery
    if progress and progress.remaining:
        checked = ~pending_startup(runs.c.id)
        return checked if allowed is None else allowed & checked
    return allowed


_queued = (
    select(run_continuations.c.run_id)
    .where(run_continuations.c.run_id == runs.c.id, run_continuations.c.status == "queued")
    .correlate(runs)
    .exists()
)
_needs_check = or_(runs.c.status.in_(_waiting), (runs.c.status == "paused") & _queued)
_open_question = (
    select(run_questions.c.id)
    .where(
        run_questions.c.run_id == runs.c.id,
        run_questions.c.generation == runs.c.generation,
        run_questions.c.status == "pending",
    )
    .correlate(runs)
    .exists()
)
_native = table(
    "checkpoints",
    column("thread_id", String),
    column("checkpoint_ns", String),
    column("checkpoint_id", String),
)
_ref = runs.c.snapshot_json["checkpoint_ref"]
_retained_wait = (
    select(_native.c.checkpoint_id)
    .where(
        _native.c.thread_id == runs.c.thread_id,
        _native.c.checkpoint_ns == "",
        _native.c.checkpoint_id
        == func.json_extract(runs.c.snapshot_json, "$.checkpoint_ref.checkpoint_id"),
    )
    .correlate(runs)
    .exists()
)
_human_wait = and_(
    ~_queued,
    func.json_extract(runs.c.snapshot_json, "$.checkpoint_sync") == "confirmed",
    _ref["thread_id"].as_string() == runs.c.thread_id,
    _ref["checkpoint_ns"].as_string() == "",
    _ref["graph_version"].as_string() == runs.c.snapshot_json["graph_version"].as_string(),
    _ref["config_digest"].as_string() == runs.c.snapshot_json["config_digest"].as_string(),
    _retained_wait,
    or_(
        (runs.c.status == "waiting_input") & _open_question,
        (runs.c.status == "waiting_approval")
        & (func.json_array_length(runs.c.snapshot_json, "$.pending_approval_ids") > 0),
    ),
)


class StartupReviewQueue:
    def __init__(self, database: Database):
        self.database = database
        self.interrupted = False

    async def interrupted_models(self) -> list[ModelBinding]:
        """Read frozen bindings for bounded local preloading during recovery."""
        async with self.database.engine.connect() as conn:
            candidates = (
                await conn.execute(
                    select(runs.c.id, config_snapshots.c.snapshot_json["model_binding"])
                    .select_from(
                        runs.join(
                            config_snapshots, config_snapshots.c.id == runs.c.config_snapshot_id
                        )
                    )
                    .where(runs.c.status.in_(("running", "recovery_required")))
                    .limit(4)
                )
            ).all()
            if not candidates:
                return []
            try:
                held = await pending_restored_runs(conn)
            except ValueError:
                # The recovery sweep keeps its tickets until the review list can be verified.
                return []
        bindings = []
        for identity, value in candidates:
            if value is not None and identity not in held:
                try:
                    bindings.append(ModelBinding.model_validate(value))
                except ValidationError:
                    # Admission diagnoses an invalid binding. Import preparation has no authority.
                    continue
        return bindings

    async def queued_checkpoint(self, run: Run) -> CheckpointRef | None:
        async with self.database.engine.connect() as conn:
            payload = await conn.scalar(
                select(run_continuations.c.payload).where(
                    run_continuations.c.run_id == run.id, run_continuations.c.status == "queued"
                )
            )
        if payload is None:
            return None
        reference = CheckpointRef.model_validate(payload.get("checkpoint_ref"))
        if (
            run.checkpoint_sync != "confirmed"
            or run.checkpoint_ref != reference
            or payload.get("generation") != run.generation
        ):
            raise ValueError("The queued continuation does not match the current checkpoint.")
        return reference

    async def hold(self, identity: str, version: int, reason: str) -> None:
        async with self.database.transaction() as tx:
            row = await run_row(tx.connection, identity)
            if row["status"] not in (*_waiting, "paused"):
                return
            if row["version"] != version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The run changed during its startup check.", 412
                )
            await tx.connection.execute(
                update(run_continuations)
                .where(
                    run_continuations.c.run_id == identity, run_continuations.c.status == "queued"
                )
                .values(status="blocked")
            )
            if row["status"] != "recovery_required":
                await transition(tx, row, "recovery_required", reason)

    async def begin(self) -> None:
        async with self.database.transaction() as tx:
            conn = tx.connection
            await conn.execute(
                delete(service_meta).where(
                    _range,
                    ~select(runs.c.id)
                    .where(
                        runs.c.id == _id,
                        _needs_check,
                        runs.c.generation == func.json_extract(service_meta.c.value_json, "$"),
                    )
                    .correlate(service_meta)
                    .exists(),
                )
            )
            # Resume the unfinished portion first. Recheck the rest from native state because
            # an ordinary restart may have interrupted new work since the last receipt.
            prior = await conn.execute(update(service_meta).where(_range).values(version=2))
            self.interrupted = prior.rowcount > 0
            await conn.execute(
                insert(service_meta)
                .from_select(
                    ["key", "value_json", "version"],
                    select(
                        literal(PREFIX) + runs.c.id, func.json(runs.c.generation), literal(1)
                    ).where(_needs_check),
                )
                .on_conflict_do_nothing(index_elements=[service_meta.c.key])
            )
            count = (
                await conn.execute(select(func.count()).select_from(service_meta).where(_range))
            ).scalar_one()
        self.database.startup_recovery = (
            StartupRecoveryProgress(phase="checking", total=count, remaining=count, needs_review=0)
            if count
            else None
        )

    async def page(
        self, busy: Collection[str], preferred: Sequence[str], *, human_only: bool, size: int = 32
    ) -> list[tuple[str, bool]]:
        query = select(_id, _human_wait).select_from(_bound).where(_range)
        if human_only:
            query = query.where(_human_wait)
        if busy:
            query = query.where(service_meta.c.key.not_in([PREFIX + value for value in busy]))
        async with self.database.engine.connect() as conn:
            if preferred:
                chosen = (
                    (
                        await conn.execute(
                            query.where(
                                service_meta.c.key.in_([PREFIX + value for value in preferred])
                            ).limit(size)
                        )
                    )
                    .tuples()
                    .all()
                )
                if chosen:
                    return list(chosen)
            page = query.order_by(service_meta.c.key).limit(size)
            if self.interrupted:
                old = (await conn.execute(page.where(service_meta.c.version == 2))).tuples().all()
                if old:
                    return list(old)
                if not human_only:
                    self.interrupted = False
            return list((await conn.execute(page)).tuples())

    async def finish(self, checked: Collection[str], *, human_wait: bool = False) -> None:
        if not checked:
            return
        async with self.database.transaction() as tx:
            keys = [PREFIX + identity for identity in checked]
            removal = delete(service_meta).where(service_meta.c.key.in_(keys))
            if human_wait:
                # A committed answer may have changed the required action since the page read.
                removal = removal.where(
                    select(runs.c.id)
                    .where(runs.c.id == _id, _human_wait)
                    .correlate(service_meta)
                    .exists()
                )
            removed = list(
                (await tx.connection.scalars(removal.returning(service_meta.c.key))).all()
            )
            manual = (
                0
                if human_wait
                else (
                    await tx.connection.execute(
                        select(func.count())
                        .select_from(runs)
                        .where(
                            runs.c.id.in_([k[len(PREFIX) :] for k in removed]),
                            runs.c.status == "recovery_required",
                            ~_queued,
                        )
                    )
                ).scalar_one()
            )
            tx.may_unblock_runs = bool(removed) and not human_wait
        status = self.database.startup_recovery
        assert status is not None
        remaining = status.remaining - len(removed)
        self.database.startup_recovery = StartupRecoveryProgress(
            total=status.total,
            remaining=remaining,
            needs_review=status.needs_review + manual,
            phase="checking" if remaining else "completed",
        )
