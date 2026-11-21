"""Read only new, eligible message versions when freezing a memory-extraction job."""

from sqlalchemy import func, or_, select, true, tuple_
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import MemorySettings
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    message_versions,
    messages,
    session_messages,
)
from zeekagent.modules.storage.internal.persistence.execution_repository import (
    nested_invocation_ids,
)
from zeekagent.modules.storage.internal.persistence.execution_tables import invocations
from zeekagent.modules.storage.internal.persistence.history_queries import message_view
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.run_access import read_run_access
from zeekagent.modules.storage.internal.persistence.run_tables import config_snapshots, runs


async def extraction_configuration(
    connection: AsyncConnection, run: Run
) -> RunConfiguration | None:
    snapshot = config_snapshots.c.snapshot_json
    queued = (
        select(runs.c.id)
        .where(runs.c.session_id == run.session_id, runs.c.status == "queued")
        .exists()
    )
    existing = (
        select(jobs.c.id)
        .where(
            jobs.c.kind == "memory_extraction",
            or_(
                jobs.c.run_id == run.id,
                (
                    jobs.c.run_id.is_(None)
                    & jobs.c.status.not_in(("failed", "cancelled"))
                    & (jobs.c.payload_json["session_id"].as_string() == run.session_id)
                    & (jobs.c.payload_json["run_id"].as_string() == run.id)
                ),
            ),
        )
        .exists()
    )
    row = (
        await connection.execute(
            select(config_snapshots.c.id, snapshot["memory"].label("memory"))
            .join(runs, runs.c.config_snapshot_id == config_snapshots.c.id)
            .where(
                runs.c.id == run.id,
                snapshot["extraction_binding"]["model_ref"].as_string().is_not(None),
                ~queued.correlate(None),
                ~existing,
            )
        )
    ).first()
    if row is None or not MemorySettings.model_validate(row.memory or {}).automatic_extraction:
        return None
    value = await connection.scalar(select(snapshot).where(config_snapshots.c.id == row.id))
    configuration = RunConfiguration.model_validate(value)
    # Freeze the Run's effective ceiling for the job, including authority issued
    # after the original configuration was recorded.
    try:
        _, limit = await read_run_access(connection, run.session_id, run.id)
    except ServiceError as error:
        if error.code == ErrorCode.PERMISSION_DENIED:
            return None
        raise
    return configuration.model_copy(update={"execution_limit": limit})


async def new_extraction_messages(
    connection: AsyncConnection, session: str, epoch: int, *, user_authored_only: bool = False
) -> list[Message]:
    source = func.json_each(jobs.c.payload_json, "$.sources").table_valued("value")
    reference = tuple(
        func.json_extract(source.c.value, "$." + field) for field in ("id", "version", "digest")
    )
    covered = (
        select(*reference)
        .select_from(jobs.join(source, true()))
        .where(
            jobs.c.kind == "memory_extraction",
            jobs.c.status.not_in(("failed", "cancelled")),
            jobs.c.payload_json["session_id"].as_string() == session,
            *(field.is_not(None) for field in reference),
        )
    )
    snapshot = message_versions.c.snapshot_json
    nested = (
        nested_invocation_ids()
        .where(invocations.c.id == messages.c.invocation_id)
        .correlate(messages)
        .exists()
    )
    query = message_view(session).where(
        session_messages.c.context_epoch == epoch,
        snapshot["status"].as_string() == "completed",
        messages.c.role != "coordinator",
        ~nested,
        tuple_(
            message_versions.c.message_id,
            message_versions.c.version,
            snapshot["content_digest"].as_string(),
        ).not_in(covered),
    )
    if user_authored_only:
        # A file designation authorizes the receiving work item, not promotion of its
        # tool results or derived replies into reusable memory.
        query = query.where(messages.c.role == "user")
    return [Message.model_validate(value) for value in await connection.scalars(query)]
