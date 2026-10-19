"""Publish one idempotent, source-linked summary for a verification result."""

from typing import Any

from langchain_core.messages import HumanMessage
from sqlalchemy import select

from zeekagent.application.history import HistoryService
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import ContentBlock, Message
from zeekagent.domain.serialization import content_digest
from zeekagent.persistence.conversation_tables import messages
from zeekagent.persistence.execution_repository import execution_event, get_invocation
from zeekagent.persistence.history_queries import message_view
from zeekagent.persistence.run_tables import run_questions
from zeekagent.runtime.file_tools import FileToolMiddleware


async def decision_message(parent: FileToolMiddleware, question_id: str, text: str) -> HumanMessage:
    async with parent.journal.database.engine.connect() as connection:
        input_id = await connection.scalar(
            select(run_questions.c.input_id).where(
                run_questions.c.id == question_id,
                run_questions.c.run_id == parent.run.id,
                run_questions.c.generation == parent.run.generation,
            )
        )
        value = (
            await connection.scalar(
                message_view(parent.run.session_id, role="user").where(
                    messages.c.turn_id == parent.run.turn_id,
                    messages.c.source_ids[0].as_string() == input_id,
                )
            )
            if input_id is not None
            else None
        )
    if value is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The decision message is unavailable.", 409
        )
    message = Message.model_validate(value)
    if not any(source.id == message.id for source in parent.observer.message_sources):
        parent.observer.message_sources.append(
            ContextSource(
                id=message.id,
                version=message.version,
                digest=message.content_digest,
            )
        )
    return HumanMessage(content=text, id=message.id)


async def publish_summary(
    parent: FileToolMiddleware, content: str, reports: dict[str, Any], *, status: str
) -> Message:
    observer, run = parent.observer, parent.run
    key = content_digest({"run": run.id, "generation": run.generation})
    async with parent.journal.database.transaction() as transaction:
        existing = await transaction.connection.scalar(
            message_view(run.session_id).where(
                messages.c.invocation_id == observer.invocation_id,
                messages.c.content_json[0]["data"]["verification_key"].as_string() == key,
            )
        )
        if existing is not None:
            message = Message.model_validate(existing)
        else:
            sources = list(
                (
                    await transaction.connection.scalars(
                        select(messages.c.id).where(
                            messages.c.invocation_id.in_(
                                [
                                    item["invocation_id"]
                                    for item in reports.values()
                                    if item["invocation_id"]
                                ]
                            ),
                            messages.c.role == "assistant",
                            messages.c.status == "completed",
                        )
                    )
                ).all()
            )
            message = await HistoryService(parent.journal.database).record_message(
                transaction,
                run.session_id,
                "assistant",
                [
                    ContentBlock(
                        type="text",
                        text=content,
                        data={
                            "kind": "verification_summary",
                            "verification_key": key,
                            "status": status,
                            "checks": [
                                {"name": name, "status": item["report"]["status"]}
                                for name, item in sorted(reports.items())
                            ],
                        },
                    )
                ],
                turn_id=run.turn_id,
                invocation_id=observer.invocation_id,
                attempt_id=observer.parent_attempt_id,
                agent_name=parent.configuration.agent_ref,
                source_ids=sources,
            )
            await execution_event(
                transaction,
                run,
                await get_invocation(transaction.connection, observer.invocation_id),
                "message.completed",
                {
                    "message_id": message.id,
                    "content_digest": message.content_digest,
                    "message_url": "/api/v1/messages/" + message.id,
                },
                observer.parent_attempt_id,
            )
    if not any(source.id == message.id for source in observer.message_sources):
        observer.message_sources.append(
            ContextSource(id=message.id, version=message.version, digest=message.content_digest)
        )
    return message
