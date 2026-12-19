"""Persist native structured-output acknowledgments without inventing a tool execution."""

from typing import Any

from langchain_core.messages import ToolMessage
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.adapters.storage.api.conversation_tables import messages
from zeekagent.adapters.storage.api.execution_repository import execution_event, get_invocation
from zeekagent.adapters.storage.api.history import HistoryService
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.runs import Run


async def record_structured_messages(
    observer: ModelObserver, run: Run, response: dict[str, Any], schema_name: str
) -> None:
    for message in response.get("messages", []):
        if not isinstance(message, ToolMessage):
            continue
        recovery = message.additional_kwargs.get("zeek_report_channel_recovery")
        recovered = (
            recovery
            == {
                "original_tool_name": "report_agent_blocked",
                "report_name": schema_name,
            }
            and message.name == "report_agent_blocked"
        )
        if message.name != schema_name and not recovered:
            continue
        owner = next(
            (
                call
                for call in reversed(list(observer.calls.values()))
                if call.output is not None
                and any(
                    item["id"] == message.tool_call_id and item["name"] == message.name
                    for item in call.output.tool_calls
                )
            ),
            None,
        )
        if owner is None:
            continue
        async with observer.journal.database.transaction() as transaction:
            exists = await transaction.connection.scalar(
                select(messages.c.id).where(
                    messages.c.attempt_id == owner.attempt_id,
                    messages.c.role == "tool",
                    messages.c.content_json[0]["tool_call_id"].as_string() == message.tool_call_id,
                )
            )
            if exists is not None:
                continue
            saved = await HistoryService(observer.journal.database).record_message(
                transaction,
                run.session_id,
                "tool",
                [
                    ContentBlock(
                        type="tool_result",
                        tool_call_id=message.tool_call_id,
                        tool_name=message.name,
                        text=message.text,
                        data={
                            "status": message.status,
                            "native_structured_output": True,
                            **({"report_channel_recovery": recovery} if recovered else {}),
                        },
                    )
                ],
                turn_id=run.turn_id,
                invocation_id=observer.invocation_id,
                attempt_id=owner.attempt_id,
            )
            await execution_event(
                transaction,
                run,
                await get_invocation(transaction.connection, observer.invocation_id),
                "message.completed",
                {
                    "message_id": saved.id,
                    "content_digest": saved.content_digest,
                    "message_url": "/api/v1/messages/" + saved.id,
                },
                owner.attempt_id,
            )
