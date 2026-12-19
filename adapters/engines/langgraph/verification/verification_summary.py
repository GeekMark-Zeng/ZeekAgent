"""Publish one idempotent, source-linked summary for a verification result."""

from typing import Any

from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.storage.api.conversation_tables import messages
from zeekagent.adapters.storage.api.execution_repository import execution_event, get_invocation
from zeekagent.adapters.storage.api.history import HistoryService
from zeekagent.adapters.storage.api.history_queries import message_view
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.resources import ContentBlock, Message
from zeekagent.domain.serialization import content_digest


async def publish_summary(
    parent: FileToolMiddleware, content: str, reports: dict[str, Any], *, status: str
) -> Message:
    observer, run = parent.observer, parent.run
    key = content_digest(
        {
            "run": run.id,
            "generation": run.generation,
            "status": status,
            "reports": reports,
        }
    )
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
