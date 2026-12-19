"""Inspect explicit terminal recovery without creating a new execution line."""

from typing import Any

from sqlalchemy import or_, select, update

from zeekagent.adapters.engines.langgraph.agent.api.runs import RunService
from zeekagent.adapters.engines.langgraph.agent.internal.application.replay_files import (
    capture_replay_files,
)
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import WorkingCopyService
from zeekagent.adapters.storage.api import conversation_tables as history
from zeekagent.adapters.storage.api import execution_tables as execution_tables
from zeekagent.adapters.storage.api import run_tables as tables
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.development_repository import get_development, require_settled
from zeekagent.adapters.storage.api.development_tables import development_executions
from zeekagent.adapters.storage.api.fork_tables import copy_snapshot_cursors
from zeekagent.adapters.storage.api.jobs import JobService
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.process_tables import processes
from zeekagent.adapters.storage.api.run_repository import run_row, save_run, transition
from zeekagent.adapters.storage.api.transactions import Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import Run, RunConfiguration


def blocked(message: str, reason: str, **details: Any) -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_CONFLICT,
        message,
        409,
        details={"reason": reason, **details},
    )


async def inspect_terminal_boundary(transaction: Transaction, run: Run) -> dict[str, Any]:
    connection = transaction.connection
    completion = None
    if run.status == "cancelled":
        from zeekagent.adapters.engines.langgraph.execution.api.user_decisions import (
            saved_completion,
        )

        completion = await saved_completion(connection, run)
    session = (
        (
            await connection.execute(
                select(history.sessions).where(history.sessions.c.id == run.session_id)
            )
        )
        .mappings()
        .one()
    )
    if session["archived_at"] is not None or session["active_run_id"] not in {None, run.id}:
        raise ServiceError(ErrorCode.SESSION_BUSY, "The session is not idle for recovery.", 409)
    newer = await connection.scalar(
        select(tables.runs.c.id)
        .where(
            tables.runs.c.session_id == run.session_id,
            tables.runs.c.id != run.id,
            or_(
                tables.runs.c.created_at >= run.created_at.isoformat(),
                tables.runs.c.status == "queued",
            ),
        )
        .limit(1)
    )
    if newer is not None:
        raise ServiceError(
            ErrorCode.SESSION_BUSY,
            "A newer task exists. Review it before continuing this execution.",
            409,
            details={"run_id": newer},
        )
    if await connection.scalar(
        select(execution_tables.attempts.c.id)
        .where(
            execution_tables.attempts.c.run_id == run.id,
            execution_tables.attempts.c.status == "running",
        )
        .limit(1)
    ):
        raise blocked(
            "Reconcile unfinished execution attempts before continuing.", "unfinished_attempt"
        )
    copy_id = session["working_copy_id"]
    affected = (
        or_(
            operations.c.run_id == run.id,
            operations.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
            == copy_id,
        )
        if copy_id
        else operations.c.run_id == run.id
    )
    unresolved = await connection.scalar(
        select(operations.c.id)
        .where(affected, operations.c.status.in_(["running", "unknown"]))
        .limit(1)
    )
    if unresolved is not None:
        raise ServiceError(
            ErrorCode.OPERATION_RESULT_UNKNOWN,
            "Reconcile every pending effect before continuing.",
            409,
            details={"operation_id": unresolved},
        )
    if await connection.scalar(
        select(processes.c.id)
        .join(operations, operations.c.id == processes.c.operation_id)
        .where(
            affected,
            processes.c.status.in_(["starting", "running", "stopping", "recovery_required"]),
        )
        .limit(1)
    ):
        raise blocked("Settle active processes before continuing.", "active_process")
    if copy_id and await connection.scalar(
        select(operations.c.id)
        .where(
            affected,
            operations.c.run_id != run.id,
            operations.c.snapshot_json["created_at"].as_string() >= run.created_at.isoformat(),
            operations.c.status != "not_started",
        )
        .limit(1)
    ):
        raise blocked(
            "Another execution changed this working copy. Review its effects first.",
            "workspace_execution_changed",
        )
    configuration = RunConfiguration.model_validate(
        await connection.scalar(
            select(tables.config_snapshots.c.snapshot_json).where(
                tables.config_snapshots.c.id
                == (await run_row(connection, run.id))["config_snapshot_id"]
            )
        )
    )
    if configuration.development_id is not None:
        development = await get_development(connection, configuration.development_id)
        entry = (
            (
                await connection.execute(
                    select(development_executions).where(development_executions.c.run_id == run.id)
                )
            )
            .mappings()
            .one_or_none()
        )
        newer_execution = await connection.scalar(
            select(development_executions.c.run_id)
            .where(
                development_executions.c.development_id == configuration.development_id,
                development_executions.c.run_id != run.id,
                development_executions.c.epoch >= configuration.development_epoch,
            )
            .limit(1)
        )
        if (
            entry is None
            or entry["status"] != "settled"
            or entry["epoch"] != configuration.development_epoch
            or development.active_run_id not in {None, run.id}
            or development.status not in {"paused", "recovery_required"}
            or newer_execution is not None
        ):
            raise blocked(
                "The original development permit is no longer recoverable.", "development_changed"
            )
        await require_settled(connection, configuration.development_id)
    cursor = None
    if copy_id:
        cursor = (
            (
                await connection.execute(
                    select(copy_snapshot_cursors).where(
                        copy_snapshot_cursors.c.working_copy_id == copy_id
                    )
                )
            )
            .mappings()
            .one_or_none()
        )
        if (
            cursor is None
            or cursor["snapshot_epoch"] != cursor["effect_epoch"]
            or not cursor["snapshot_id"]
        ):
            raise blocked(
                "A confirmed file boundary is required before continuing.",
                "file_boundary_unavailable",
            )
    return {
        "session_version": session["version"],
        "working_copy_id": copy_id,
        "snapshot_id": cursor["snapshot_id"] if cursor else None,
        "effect_epoch": cursor["effect_epoch"] if cursor else None,
        "development_id": configuration.development_id,
        "completion_input_id": completion,
    }


async def inspect_terminal_files(runs: RunService, run: Run) -> dict[str, Any]:
    async with runs.database.transaction() as transaction:
        boundary = await inspect_terminal_boundary(transaction, run)
    await check_recovery_files(runs, run, boundary)
    return boundary


async def check_recovery_files(runs: RunService, run: Run, boundary: dict[str, Any]) -> None:
    if boundary["working_copy_id"] is not None:
        copies = WorkingCopyService(
            runs.database,
            runs.settings,
            JobService(runs.database),
            ArtifactService(runs.database, runs.settings),
        )
        compared = await capture_replay_files(
            copies,
            boundary["working_copy_id"],
            {"snapshot_id": boundary["snapshot_id"]},
            run.id,
            publish=False,
        )
        if compared["changed_paths"]:
            raise blocked(
                "Files changed since the saved execution boundary. Review them before "
                "continuing; current files are retained.",
                "continuation_files_changed",
                changed_paths=compared["changed_paths"],
            )


async def reopen_terminal_run(
    runs: RunService, transaction: Transaction, run: Run, boundary: dict[str, Any]
) -> Run:
    if await inspect_terminal_boundary(transaction, run) != boundary:
        raise blocked(
            "The recovery boundary changed during inspection.", "continuation_boundary_changed"
        )
    if boundary["development_id"] is not None:
        await transaction.connection.execute(
            update(development_executions)
            .where(development_executions.c.run_id == run.id)
            .values(status="queued")
        )
    reopened = await transition(
        transaction,
        await run_row(transaction.connection, run.id),
        "recovery_required",
        "The terminal execution passed explicit checkpoint continuation checks.",
        allow_terminal_recovery=True,
    )
    reopened = await save_run(transaction, reopened, slot_session_id=run.session_id)
    await transaction.connection.execute(
        update(history.sessions)
        .where(history.sessions.c.id == run.session_id)
        .values(active_run_id=run.id, version=history.sessions.c.version + 1)
    )
    await transaction.connection.execute(
        update(history.turns)
        .where(history.turns.c.id == run.turn_id)
        .values(status="active", version=history.turns.c.version + 1)
    )
    return reopened
