"""Read-only run observations used by context middleware."""

from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.modules.storage.api.workflow_activity import inline_guidance_enabled
from zeekagent.modules.storage.internal.persistence.conversation_tables import messages
from zeekagent.modules.storage.internal.persistence.history_queries import message_view
from zeekagent.modules.storage.internal.persistence.run_repository import run_record, run_row
from zeekagent.modules.storage.internal.persistence.transactions import Database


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

    async def run(self, run_id: str) -> Run:
        async with self._database.engine.connect() as connection:
            return run_record(await run_row(connection, run_id))

    async def inline_guidance_allowed(self, run: Run, configuration: RunConfiguration) -> bool:
        return await inline_guidance_enabled(self._database, run, configuration)
