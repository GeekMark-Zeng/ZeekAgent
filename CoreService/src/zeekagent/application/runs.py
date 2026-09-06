"""Accept and claim persistent runs independently of HTTP client lifetimes."""

from typing import Literal

from pydantic import JsonValue
from sqlalchemy import insert, select, update

from zeekagent.application.history import HistoryService
from zeekagent.config import AppSettings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import SnapshotPage
from zeekagent.domain.runs import (
    TERMINAL_STATUSES,
    Run,
    RunCancel,
    RunConfiguration,
    TurnCreate,
)
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.persistence import conversation_tables as history
from zeekagent.persistence import run_tables as tables
from zeekagent.persistence.pagination import Paginator
from zeekagent.persistence.run_repository import (
    accepted,
    check_identity,
    run_event,
    run_record,
    run_row,
    transition,
)
from zeekagent.persistence.transactions import Database, MutationResult, Transaction

GRAPH_VERSION = "zeek-main-v1"


class RunService:
    def __init__(self, database: Database, settings: AppSettings) -> None:
        self.database = database
        self.settings = settings
        self.history = HistoryService(database)
        self.paginator = Paginator(database)

    async def get(self, run_id: str) -> Run:
        async with self.database.engine.connect() as connection:
            return run_record(await run_row(connection, run_id))

    async def configuration(self, run_id: str) -> RunConfiguration:
        async with self.database.engine.connect() as connection:
            row = await run_row(connection, run_id)
            value = await connection.scalar(
                select(tables.config_snapshots.c.snapshot_json).where(
                    tables.config_snapshots.c.id == row["config_snapshot_id"]
                )
            )
        return RunConfiguration.model_validate(value)

    async def create_turn(self, session_id: str, request: TurnCreate, key: str) -> MutationResult:
        async def create(transaction: Transaction) -> MutationResult:
            session = (
                (
                    await transaction.connection.execute(
                        select(history.sessions).where(history.sessions.c.id == session_id)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if session is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Session not found.", 404)
            if request.busy_action == "reject" and session["active_run_id"] is not None:
                raise ServiceError(
                    ErrorCode.SESSION_BUSY,
                    "The session has an active run.",
                    409,
                    details={"active_run_id": session["active_run_id"]},
                )
            mode = request.mode or session["default_agent"]
            if mode not in {"build", "plan"}:
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "The main agent is unavailable.", 404
                )
            model_ref = (
                request.model_ref
                if "model_ref" in request.model_fields_set
                else session["model_ref"]
            )
            configuration = RunConfiguration(
                mode=mode,
                model_ref=model_ref,
                execution_mode=session["execution_mode"],
                workspace_id=session["workspace_id"],
                context_epoch=session["context_epoch"],
                limits=self.settings.limits.model_dump(mode="json"),
            )
            digest = content_digest(configuration.model_dump(mode="json"))
            turn = await self.history.record_turn(transaction, session_id, request.input)
            now = utc_now()
            config_id = new_id("config")
            run = Run(
                id=new_id("run"),
                created_at=now,
                updated_at=now,
                turn_id=turn.id,
                session_id=session_id,
                status="queued",
                thread_id=new_id("thread"),
                config_digest=digest,
                graph_version=GRAPH_VERSION,
            )
            await transaction.connection.execute(
                insert(tables.config_snapshots).values(
                    id=config_id,
                    digest=digest,
                    snapshot_json=configuration.model_dump(mode="json"),
                    created_at=now.isoformat(),
                )
            )
            await transaction.connection.execute(
                insert(tables.graph_threads).values(
                    thread_id=run.thread_id,
                    session_id=session_id,
                    graph_version=run.graph_version,
                    config_digest=digest,
                    status="queued",
                )
            )
            await transaction.connection.execute(
                insert(tables.runs).values(
                    id=run.id,
                    version=1,
                    created_at=now.isoformat(),
                    updated_at=now.isoformat(),
                    session_id=session_id,
                    turn_id=turn.id,
                    thread_id=run.thread_id,
                    config_snapshot_id=config_id,
                    generation=1,
                    status="queued",
                    snapshot_json=run.model_dump(mode="json"),
                )
            )
            await transaction.connection.execute(
                update(history.turns)
                .where(history.turns.c.id == turn.id)
                .values(effective_run_id=run.id)
            )
            await run_event(transaction, run, "run.created", {"status": "queued", "version": 1})
            return accepted(run)

        return await self.database.mutate(
            "POST",
            f"/api/v1/sessions/{session_id}/turns",
            key,
            request.model_dump(mode="json", exclude_unset=True),
            create,
        )

    async def claim(self, worker_owner: str) -> Run | None:
        async with self.database.transaction() as transaction:
            candidates = (
                select(tables.runs)
                .join(history.sessions, history.sessions.c.id == tables.runs.c.session_id)
                .join(history.turns, history.turns.c.id == tables.runs.c.turn_id)
                .where(
                    tables.runs.c.status == "queued",
                    history.sessions.c.active_run_id.is_(None),
                    history.sessions.c.archived_at.is_(None),
                )
                .order_by(history.turns.c.created_at, history.turns.c.ordinal, tables.runs.c.id)
                .limit(1)
            )
            row = (await transaction.connection.execute(candidates)).mappings().one_or_none()
            if row is None:
                return None
            return await transition(transaction, row, "running", worker_owner=worker_owner)

    async def cancel(
        self, run_id: str, request: RunCancel, version: int, key: str
    ) -> MutationResult:
        if request.expected_version != version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match and expected_version must agree."
            )

        async def cancel(transaction: Transaction) -> MutationResult:
            row = await run_row(transaction.connection, run_id)
            run = run_record(row)
            check_identity(run, version=version, generation=request.expected_generation)
            if run.status in TERMINAL_STATUSES or run.status == "cancelling":
                return accepted(run)
            run = await transition(
                transaction, row, "cancelling", request.reason, worker_owner=row["worker_owner"]
            )
            return accepted(run)

        return await self.database.mutate(
            "POST",
            f"/api/v1/runs/{run_id}/cancel",
            key,
            request.model_dump(mode="json"),
            cancel,
            semantic_headers={"If-Match": f'"{version}"'},
        )

    async def finish(
        self,
        run_id: str,
        generation: int,
        status: Literal["succeeded", "failed", "cancelled", "recovery_required"],
        reason: str | None = None,
    ) -> Run:
        async with self.database.transaction() as transaction:
            row = await run_row(transaction.connection, run_id)
            run = run_record(row)
            check_identity(run, generation=generation)
            if run.status in TERMINAL_STATUSES:
                return run
            if status == "succeeded" and run.pending_input_ids:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Pending input must be processed before completing the run.",
                    409,
                )
            return await transition(transaction, row, status, reason)

    async def set_waiting(
        self,
        run_id: str,
        generation: int,
        status: Literal["paused", "waiting_input", "waiting_approval"],
        reason: str,
    ) -> Run:
        async with self.database.transaction() as transaction:
            row = await run_row(transaction.connection, run_id)
            check_identity(run_record(row), generation=generation)
            return await transition(transaction, row, status, reason)

    async def recover_interrupted(self) -> list[Run]:
        recovered = []
        async with self.database.transaction() as transaction:
            rows = (
                (
                    await transaction.connection.execute(
                        select(tables.runs).where(
                            tables.runs.c.status.in_(["running", "cancelling"])
                        )
                    )
                )
                .mappings()
                .all()
            )
            for row in rows:
                if row["status"] == "cancelling" and row["slot_session_id"] is None:
                    recovered.append(await transition(transaction, row, "cancelled"))
                else:
                    run = await transition(
                        transaction,
                        row,
                        "recovery_required",
                        "The previous worker stopped before reconciliation.",
                    )
                    await run_event(
                        transaction,
                        run,
                        "recovery.required",
                        {
                            "operation_ids": [],
                            "reason": "Worker ownership was interrupted.",
                            "available_actions": ["reconcile", "abort"],
                        },
                    )
                    recovered.append(run)
        return recovered

    async def list_turn_runs(
        self,
        turn_id: str,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
    ) -> SnapshotPage:
        async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
            if (
                await transaction.connection.scalar(
                    select(history.turns.c.id).where(history.turns.c.id == turn_id)
                )
                is None
            ):
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Turn not found.", 404)
            values = (
                (
                    await transaction.connection.execute(
                        select(tables.runs.c.snapshot_json)
                        .where(tables.runs.c.turn_id == turn_id)
                        .order_by(tables.runs.c.created_at, tables.runs.c.id)
                    )
                )
                .scalars()
                .all()
            )
            return [Run.model_validate(value).model_dump(mode="json") for value in values]

        return await self.paginator.page(
            {"resource": "turn_runs", "turn_id": turn_id},
            reader,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
