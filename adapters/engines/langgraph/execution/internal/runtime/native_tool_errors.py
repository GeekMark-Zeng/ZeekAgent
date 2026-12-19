"""Persist LangChain's repaired tool results without executing malformed calls."""

from typing import TYPE_CHECKING

from langchain_core.messages import BaseMessage, ToolMessage
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.internal.runtime.tool_argument_recovery import (
    argument_feedback,
)
from zeekagent.adapters.storage.api.conversation_tables import messages
from zeekagent.adapters.storage.api.execution_repository import execution_event, get_invocation
from zeekagent.adapters.storage.api.history import HistoryService
from zeekagent.adapters.storage.api.history_queries import latest_message
from zeekagent.adapters.storage.api.run_repository import run_record, run_row
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.resources import ContentBlock
from zeekagent.domain.serialization import canonical_json

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
        ModelObserver,
        ObservedModelCall,
    )


async def record_invalid_output(observer: "ModelObserver", call: "ObservedModelCall") -> None:
    """Close observed invalid calls after their assistant output is durably sealed."""
    if call.invalid_feedback_recorded or call.output is None or not call.output.invalid_tool_calls:
        return
    errors: list[BaseMessage] = []
    for invalid in call.output.invalid_tool_calls:
        identifier = invalid.get("id")
        if not isinstance(identifier, str) or not identifier:
            continue
        feedback = argument_feedback(invalid)
        errors.append(
            ToolMessage(
                content="Malformed tool arguments were not executed. "
                + canonical_json(
                    {"tool": invalid.get("name"), "parse_error": feedback["parse_error"]}
                ),
                tool_call_id=identifier,
                name=invalid.get("name") or "unknown",
                status="error",
            )
        )
    await record_native_tool_errors(observer, [errors])
    call.invalid_feedback_recorded = True


async def record_native_tool_errors(
    observer: "ModelObserver", groups: list[list[BaseMessage]]
) -> None:
    for group in groups:
        for message in group:
            if not isinstance(message, ToolMessage) or message.status != "error":
                continue
            owner = next(
                (
                    call
                    for call in reversed(list(observer.calls.values()))
                    if call.output is not None
                    and any(
                        item.get("id") == message.tool_call_id
                        for item in call.output.invalid_tool_calls
                    )
                ),
                None,
            )
            if owner is None or owner.output is None:
                continue
            invalid = next(
                item
                for item in owner.output.invalid_tool_calls
                if item.get("id") == message.tool_call_id
            )
            async with observer.journal.database.transaction() as transaction:
                existing = await transaction.connection.scalar(
                    select(messages.c.id).where(
                        messages.c.attempt_id == owner.attempt_id,
                        messages.c.role == "tool",
                        messages.c.content_json[0]["tool_call_id"].as_string()
                        == message.tool_call_id,
                    )
                )
                if existing is not None:
                    saved = await latest_message(transaction.connection, existing)
                else:
                    invocation = await get_invocation(
                        transaction.connection, observer.invocation_id
                    )
                    run = run_record(await run_row(transaction.connection, invocation.run_id))
                    saved = await HistoryService(observer.journal.database).record_message(
                        transaction,
                        run.session_id,
                        "tool",
                        [
                            ContentBlock(
                                type="tool_result",
                                tool_call_id=message.tool_call_id,
                                tool_name=invalid.get("name") or message.name or "unknown",
                                text=message.text,
                                data={"status": "error", "native_invalid_tool_call": True},
                            )
                        ],
                        turn_id=run.turn_id,
                        invocation_id=observer.invocation_id,
                        attempt_id=owner.attempt_id,
                    )
                    await execution_event(
                        transaction,
                        run,
                        invocation,
                        "message.completed",
                        {
                            "message_id": saved.id,
                            "content_digest": saved.content_digest,
                            "message_url": "/api/v1/messages/" + saved.id,
                        },
                        owner.attempt_id,
                    )
            source = ContextSource(id=saved.id, version=saved.version, digest=saved.content_digest)
            if message.id is not None:
                observer.source_aliases[message.id] = saved.id
            if owner.output.id is not None:
                sources = observer.input_source_groups.setdefault(owner.output.id, [])
                if source not in sources:
                    sources.append(source)
