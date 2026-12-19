"""Read durable workflow activity without depending on workflow execution."""

from sqlalchemy import select

from zeekagent.adapters.storage.internal.persistence.conversation_tables import messages
from zeekagent.adapters.storage.internal.persistence.execution_tables import attempts, invocations
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.runs import Run, RunConfiguration


async def workflow_in_progress(database: Database, run: Run, key: str | None = None) -> bool:
    parents = (
        select(attempts.c.parent_attempt_id)
        .where(
            attempts.c.run_id == run.id,
            attempts.c.invocation_id == invocations.c.id,
        )
        .correlate(invocations)
    )
    receipt = (
        select(messages.c.id)
        .where(
            messages.c.turn_id == run.turn_id,
            messages.c.role == "tool",
            messages.c.attempt_id.in_(parents),
        )
        .correlate(invocations)
        .exists()
    )
    statement = select(invocations.c.id).where(
        invocations.c.run_id == run.id,
        invocations.c.generation == run.generation,
        invocations.c.snapshot_json["kind"].as_string() == "workflow",
        invocations.c.parent_id.is_not(None),
        invocations.c.execution_key.startswith("workflow-tool:"),
        ~receipt,
    )
    if key is not None:
        statement = statement.where(invocations.c.execution_key == "workflow-tool:" + key)
    async with database.engine.connect() as connection:
        return await connection.scalar(statement.limit(1)) is not None


async def inline_guidance_enabled(
    database: Database, run: Run, configuration: RunConfiguration
) -> bool:
    return configuration.inline_workflow_guidance or (
        configuration.tracks_workflow_guidance and await workflow_in_progress(database, run)
    )
