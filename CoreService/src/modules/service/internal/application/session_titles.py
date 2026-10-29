"""Persist generated titles independently of conversation execution."""

from sqlalchemy import select

from zeekagent.domain.jobs import JobResult, SessionTitleJobResult
from zeekagent.domain.runs import RunConfiguration
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.session_starts import GeneratedSessionTitle, SessionFromMessage
from zeekagent.modules.service.internal.application.session_starts import SessionStartService
from zeekagent.modules.storage.api.conversation_tables import sessions
from zeekagent.modules.storage.api.job_tables import jobs
from zeekagent.modules.storage.api.jobs import JobLease
from zeekagent.modules.storage.api.resource_records import configuration_event, session_record
from zeekagent.modules.storage.api.transactions import Transaction


class SessionTitleService:
    def __init__(self, starts: SessionStartService) -> None:
        self.starts = starts

    async def execute(self, lease: JobLease) -> SessionTitleJobResult:
        session_id = str(lease.payload["session_id"])
        async with self.starts.database.engine.connect() as connection:
            payload = await connection.scalar(
                select(jobs.c.payload_json).where(jobs.c.id == lease.job.id)
            )
        assert payload is not None
        if payload.get("user_renamed"):
            current = await self.starts.resources.get_session(session_id)
            return SessionTitleJobResult(session_id=session_id, title=current.title)
        request = SessionFromMessage.model_validate(lease.payload["request"])
        configuration = RunConfiguration.model_validate(lease.payload["configuration"])
        prompt, images, configuration = await self.starts.title_input(request, configuration)
        title, usage = await self.starts.model.generate(
            GeneratedSessionTitle, configuration, prompt, image_blocks=images or None
        )
        return SessionTitleJobResult(session_id=session_id, title=title.title, usage=usage)

    async def publish(self, transaction: Transaction, lease: JobLease, result: JobResult) -> None:
        assert isinstance(result, SessionTitleJobResult)
        payload = await transaction.connection.scalar(
            select(jobs.c.payload_json).where(jobs.c.id == lease.job.id)
        )
        assert payload is not None
        if payload.get("user_renamed"):
            return
        row = (
            (
                await transaction.connection.execute(
                    select(sessions).where(sessions.c.id == result.session_id)
                )
            )
            .mappings()
            .one()
        )
        await transaction.update_versioned(
            sessions,
            result.session_id,
            row["version"],
            {"title": result.title, "updated_at": utc_now().isoformat()},
        )
        updated = (
            (
                await transaction.connection.execute(
                    select(sessions).where(sessions.c.id == result.session_id)
                )
            )
            .mappings()
            .one()
        )
        await configuration_event(transaction, "session", session_record(updated))
        result.applied = True
