"""Commit a saved terminal reply only after the workflow issues delivery authority."""

from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage

from zeekagent.adapters.engines.langgraph.agent.internal.delivery.delivery_stage import (
    delivery_error,
    require_delivery,
)
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import (
    ModelObserver,
    public_blocks,
)
from zeekagent.adapters.engines.langgraph.execution.api.policy import SteeringBoundary
from zeekagent.adapters.storage.api import conversation_tables as tables
from zeekagent.adapters.storage.api.execution import require_running
from zeekagent.adapters.storage.api.execution_repository import execution_event, get_invocation
from zeekagent.adapters.storage.api.history import HistoryService
from zeekagent.adapters.storage.api.history_queries import latest_message, message_view
from zeekagent.adapters.storage.api.run_repository import read_input_boundary
from zeekagent.domain.resources import ContentBlock, Message
from zeekagent.domain.runs import Run


def reply_payload(blocks: Sequence[ContentBlock]) -> list[dict[str, Any]]:
    """Ignore retired observation metadata only when comparing historical saved replies."""
    result = []
    for block in blocks:
        value = block.model_dump(mode="json", exclude={"block_id"})
        if block.type == "reasoning" and isinstance(value["data"], dict):
            data = dict(value["data"])
            data.pop("reasoning_timing", None)
            value["data"] = data or None
        result.append(value)
    return result


async def publish_saved_reply(
    state: dict[str, Any], run: Run, observer: ModelObserver, *, scope_id: str | None = None
) -> None:
    """Reuse the original reply without another generation or completed tool replay."""
    require_delivery(state, run, scope_id=scope_id)
    candidate = next(
        (
            item
            for item in reversed(state["messages"])
            if isinstance(item, AIMessage)
            and (
                not item.tool_calls
                or (scope_id is not None and state.get("structured_response") is not None)
            )
            and not item.invalid_tool_calls
            and item.additional_kwargs.get("zeek_workflow_stage") in {"implementation", "repair"}
        ),
        None,
    )
    if candidate is None:
        raise delivery_error("The saved execution handoff is unavailable.")
    marker = candidate.additional_kwargs.get("zeek_workflow_output", {})
    attempt_id = marker.get("attempt_id")
    source = marker.get("message_id")
    if not isinstance(attempt_id, str) or not isinstance(source, str):
        raise delivery_error("The saved execution handoff has no observed model attempt.")
    blocks = public_blocks(candidate)
    payload = reply_payload(blocks)
    history = HistoryService(observer.journal.database)
    async with observer.journal.database.transaction() as transaction:
        current = await read_input_boundary(
            transaction.connection, run.id, include_adoption=scope_id in (None, run.id)
        )
        require_running(current, run.generation)
        if current.pending:
            raise SteeringBoundary()
        # The source attempt is stable across a crash between publication and checkpointing.
        # Query and insert share the database's serialized write transaction.
        original = await latest_message(transaction.connection, source)
        if (
            original.attempt_id != attempt_id
            or original.turn_id != run.turn_id
            or original.invocation_id != observer.invocation_id
        ):
            raise delivery_error("The saved reply does not belong to this task.")
        existing = reply_payload(original.content_blocks)
        if original.status == "completed" and existing == payload:
            return
        invocation = await get_invocation(transaction.connection, observer.invocation_id)
        reasoning_only = (
            original.status in {"streaming", "completed"}
            and bool(existing)
            and existing == [block for block in payload if block["type"] == "reasoning"]
        )
        if existing and not reasoning_only:
            raise delivery_error("The saved stream already contains a different published result.")
        if original.status == "streaming" or (original.status == "completed" and not existing):
            if reasoning_only:
                # The outer graph has not finalized this live reasoning stream yet.
                # Preserve observed block identities while adding its authorized answer.
                retained = iter(original.content_blocks)
                blocks = [
                    next(retained) if block.type == "reasoning" else block for block in blocks
                ]
            message = await history.update_message(
                transaction, original.id, blocks, "completed", publish_withheld=True
            )
        else:
            # Completed reasoning is an execution activity, not a conflicting final reply.
            # Preserve it once and publish only the missing answer with source provenance.
            published = (
                [block for block in blocks if block.type != "reasoning"]
                if reasoning_only
                else blocks
            )
            previous = await transaction.connection.scalar(
                message_view(run.session_id, "assistant").where(
                    tables.messages.c.turn_id == run.turn_id,
                    tables.messages.c.source_ids == [source],
                )
            )
            if previous is not None:
                saved = Message.model_validate(previous)
                if reply_payload(saved.content_blocks) != reply_payload(published):
                    raise delivery_error(
                        "The saved stream already contains a different published result."
                    )
                return
            message = await history.record_message(
                transaction,
                run.session_id,
                "assistant",
                published,
                turn_id=run.turn_id,
                invocation_id=invocation.id,
                agent_name=invocation.agent_ref,
                source_ids=[source],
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
