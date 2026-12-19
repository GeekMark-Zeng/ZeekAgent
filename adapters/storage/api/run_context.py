"""Read-only run observations used by context middleware."""

from dataclasses import dataclass

from sqlalchemy import select

from zeekagent.adapters.storage.api.workflow_activity import inline_guidance_enabled
from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    message_versions,
    messages,
    turns,
)
from zeekagent.adapters.storage.internal.persistence.history_queries import message_view
from zeekagent.adapters.storage.internal.persistence.run_repository import run_record, run_row
from zeekagent.adapters.storage.internal.persistence.task_constraints import (
    input_texts,
    read_scope,
    scope_id,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.task_constraints import TaskConstraintState


@dataclass(frozen=True)
class InitialRunInputs:
    scope: TaskConstraintState
    texts: list[str]
    sources: list[ContextSource]


class RunContextQueries:
    def __init__(self, database: Database) -> None:
        self._database = database

    async def user_text(self, run_id: str) -> str:
        async with self._database.engine.connect() as connection:
            run = run_record(await run_row(connection, run_id))
            values = (
                await connection.execute(
                    message_view(run.session_id).where(
                        messages.c.turn_id == run.turn_id,
                        messages.c.role == "user",
                    )
                )
            ).scalars()
            return "\n".join(
                block.text
                for value in values
                for block in Message.model_validate(value).content_blocks
                if block.type == "text" and block.text
            )

    async def initial_inputs(self, run: Run) -> InitialRunInputs | None:
        async with self._database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            ordinal = await connection.scalar(
                select(turns.c.ordinal).where(turns.c.id == run.turn_id)
            )
            if ordinal != 1:
                return None
            previous = await connection.scalar(
                message_view(run.session_id, role="assistant")
                .with_only_columns(messages.c.id)
                .limit(1)
            )
            scope = await read_scope(connection, scope_id(run))
            if previous is not None or scope is None:
                return None
            versions = await connection.execute(
                message_view(run.session_id, role="user")
                .where(messages.c.turn_id == run.turn_id)
                .with_only_columns(
                    messages.c.id,
                    message_versions.c.version,
                    message_versions.c.snapshot_json["content_digest"].as_string(),
                )
            )
            return InitialRunInputs(
                scope,
                await input_texts(connection, scope),
                [
                    ContextSource(id=identifier, version=version, digest=digest)
                    for identifier, version, digest in versions
                ],
            )

    async def run(self, run_id: str) -> Run:
        async with self._database.engine.connect() as connection:
            return run_record(await run_row(connection, run_id))

    async def inline_guidance_allowed(self, run: Run, configuration: RunConfiguration) -> bool:
        return await inline_guidance_enabled(self._database, run, configuration)
