"""Persist retry notices once with canonical ownership and transactional delivery."""

from sqlalchemy import select

from zeekagent.adapters.storage.internal.application.execution import require_running
from zeekagent.adapters.storage.internal.application.history import HistoryService
from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    messages,
    session_messages,
)
from zeekagent.adapters.storage.internal.persistence.execution_repository import (
    execution_event,
    get_invocation,
)
from zeekagent.adapters.storage.internal.persistence.history_queries import latest_message
from zeekagent.adapters.storage.internal.persistence.run_repository import run_record, run_row
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.output_rates import ModelRetryNotice
from zeekagent.domain.resources import ContentBlock, Message


class RuntimeNotices:
    def __init__(self, database: Database) -> None:
        self.database = database

    async def record_retry(self, invocation_id: str, notice: ModelRetryNotice) -> Message:
        async with self.database.transaction() as transaction:
            invocation = await get_invocation(transaction.connection, invocation_id)
            run = run_record(await run_row(transaction.connection, invocation.run_id))
            data = messages.c.content_json[0]["data"]
            previous = await transaction.connection.scalar(
                select(messages.c.id)
                .select_from(
                    session_messages.join(messages, session_messages.c.message_id == messages.c.id)
                )
                .where(
                    session_messages.c.session_id == run.session_id,
                    messages.c.invocation_id == invocation_id,
                    messages.c.role == "system",
                    data["kind"].as_string() == "model_retry",
                    data["request_id"].as_string() == notice.request_id,
                    data["retry_attempt"].as_integer() == notice.retry_attempt,
                )
            )
            if previous is not None:
                message = await latest_message(transaction.connection, previous)
                if message.content_blocks[0].data != notice.model_dump(mode="json"):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT, "A retry notice identity was reused.", 409
                    )
                return message
            require_running(run, invocation.generation)
            if invocation.status != "running":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "An active invocation is required.", 409
                )
            message = await HistoryService(self.database).record_message(
                transaction,
                run.session_id,
                "system",
                [ContentBlock(type="text", data=notice.model_dump(mode="json"))],
                turn_id=run.turn_id,
                invocation_id=invocation.id,
                agent_name=invocation.agent_ref,
            )
            await execution_event(
                transaction,
                run,
                invocation,
                "message.completed",
                {
                    "message_id": message.id,
                    "content_digest": message.content_digest,
                    "message_url": f"/api/v1/messages/{message.id}",
                },
            )
            return message
