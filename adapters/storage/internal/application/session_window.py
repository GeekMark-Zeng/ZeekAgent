"""Read window seeds and full execution envelopes using scoped storage queries."""

from dataclasses import dataclass

from sqlalchemy import exists, func, select

from zeekagent.adapters.storage.internal.persistence.context_tables import contexts
from zeekagent.adapters.storage.internal.persistence.conversation_tables import turns
from zeekagent.adapters.storage.internal.persistence.execution_repository import (
    nested_invocation_ids,
)
from zeekagent.adapters.storage.internal.persistence.resource_scope import require_session
from zeekagent.adapters.storage.internal.persistence.run_tables import config_snapshots, runs
from zeekagent.adapters.storage.internal.persistence.summary_tables import context_summaries
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.contexts import Context
from zeekagent.domain.runs import RunConfiguration


@dataclass(frozen=True)
class WindowSessionState:
    active_run_id: str | None
    context_epoch: int
    context_revision: int
    workspace_id: str | None
    model_ref: str | None


@dataclass(frozen=True)
class WindowRunIdentity:
    id: str
    turn_id: str


@dataclass(frozen=True)
class SessionWindowInputs:
    session: WindowSessionState
    run: WindowRunIdentity | None
    configuration: RunConfiguration | None
    manual_summary_ids: list[str]


class SessionWindowQueries:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def inputs(self, session_id: str) -> SessionWindowInputs:
        async with self._database.engine.connect() as connection:
            session = await require_session(connection, session_id)
            query = (
                select(runs)
                .join(turns, turns.c.id == runs.c.turn_id)
                .where(runs.c.session_id == session_id)
            )
            if session["active_run_id"]:
                query = query.where(runs.c.id == session["active_run_id"])
            else:
                query = query.where(turns.c.effective_run_id == runs.c.id)
            row = (
                (
                    await connection.execute(
                        query.order_by(turns.c.ordinal.desc(), runs.c.created_at.desc()).limit(1)
                    )
                )
                .mappings()
                .first()
            )
            configuration = (
                RunConfiguration.model_validate(
                    await connection.scalar(
                        select(config_snapshots.c.snapshot_json).where(
                            config_snapshots.c.id == row["config_snapshot_id"]
                        )
                    )
                )
                if row
                else None
            )
            manual_ids = list(
                await connection.scalars(
                    select(context_summaries.c.artifact_id).where(
                        context_summaries.c.session_id == session_id,
                        context_summaries.c.context_epoch == session["context_epoch"],
                        context_summaries.c.kind == "manual",
                        context_summaries.c.active.is_(True),
                    )
                )
            )
        return SessionWindowInputs(
            WindowSessionState(
                session["active_run_id"],
                session["context_epoch"],
                session["context_revision"],
                session["workspace_id"],
                session["model_ref"],
            ),
            WindowRunIdentity(row["id"], row["turn_id"]) if row is not None else None,
            configuration,
            manual_ids,
        )

    async def execution_context(self, session_id: str, epoch: int) -> Context | None:
        details = func.json_each(contexts.c.snapshot_json["diagnostics"]).table_valued("value")
        execution = exists(
            select(1)
            .select_from(details)
            .where(
                func.json_extract(details.c.value, "$.code") == "context_token_estimate",
                func.json_extract(details.c.value, "$.details.tool_tokens") > 0,
            )
        )
        summary = exists(
            select(1)
            .select_from(details)
            .where(func.json_extract(details.c.value, "$.code") == "summary_input_projection")
        )
        async with self._database.engine.connect() as connection:
            query = (
                select(contexts.c.snapshot_json)
                .where(
                    contexts.c.session_id == session_id,
                    contexts.c.context_epoch == epoch,
                    contexts.c.invocation_id.not_in(nested_invocation_ids()),
                    ~summary,
                )
                .order_by(contexts.c.ordinal.desc())
                .limit(1)
            )
            value = await connection.scalar(query.where(execution))
            if value is None:
                value = await connection.scalar(query)
        return Context.model_validate(value) if value is not None else None
