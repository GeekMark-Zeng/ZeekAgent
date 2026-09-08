"""Advance only future conversation context while retaining actual inputs and history."""

from sqlalchemy import select, update

from zeekagent.domain.contexts import Context, ContextClear, ContextClearResult
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.persistence.context_revisions import next_context_revision
from zeekagent.persistence.context_tables import contexts
from zeekagent.persistence.conversation_tables import sessions
from zeekagent.persistence.transactions import Database, MutationResult, Transaction


class ContextClearService:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def clear(
        self, session_id: str, request: ContextClear, version: int, key: str
    ) -> MutationResult:
        if request.expected_context_version != version:
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "If-Match must match expected_context_version.", 422
            )

        async def clear(transaction: Transaction) -> MutationResult:
            session = (
                (
                    await transaction.connection.execute(
                        select(sessions).where(sessions.c.id == session_id)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if session is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Session not found.", 404)
            if session["archived_at"] is not None:
                raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The session is archived.", 409)
            value = await transaction.connection.scalar(
                select(contexts.c.snapshot_json)
                .where(
                    contexts.c.session_id == session_id,
                    contexts.c.context_epoch == session["context_epoch"],
                )
                .order_by(contexts.c.ordinal.desc())
                .limit(1)
            )
            if value is None:
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND,
                    "No model input has been captured in this context epoch.",
                    404,
                )
            observed = Context.model_validate(value)
            if observed.version != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The observed context changed.", 412)
            now, revision, epoch = (
                utc_now(),
                await next_context_revision(transaction, session_id),
                session["context_epoch"] + 1,
            )
            await transaction.connection.execute(
                update(sessions)
                .where(sessions.c.id == session_id)
                .values(
                    context_epoch=epoch,
                    pin_version=sessions.c.pin_version + 1,
                    version=sessions.c.version + 1,
                    updated_at=now.isoformat(),
                )
            )
            projection = Context(
                id=new_id("projection"),
                version=revision,
                created_at=now,
                updated_at=now,
                kind="projection",
                session_id=session_id,
                context_epoch=epoch,
                message_ids=[],
                memory_ids=[],
                input_digest=content_digest([]),
                estimated_input_tokens=0,
                diagnostics=[
                    Diagnostic(
                        code="cleared_projection",
                        severity="info",
                        message="This is an empty future projection, not an observed model input. "
                        "Memories remain stored and are retrieved independently.",
                    )
                ],
            )
            result = ContextClearResult(
                context=projection,
                source_context_id=observed.id,
                effective_at="next_turn" if session["active_run_id"] else "now",
            )
            await transaction.append_event(
                EventDraft(
                    type="configuration.changed",
                    session_id=session_id,
                    payload={
                        "resource_id": session_id,
                        "resource_kind": "context_epoch",
                        "version": revision,
                        "config_digest": content_digest(result.model_dump(mode="json")),
                    },
                )
            )
            return MutationResult(status_code=200, body=result.model_dump(mode="json"))

        return await self.database.mutate(
            "POST",
            f"/api/v1/sessions/{session_id}/context/clear",
            key,
            request.model_dump(mode="json"),
            clear,
            semantic_headers={"If-Match": f'"{version}"'},
        )
