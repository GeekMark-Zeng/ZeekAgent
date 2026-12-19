"""Restore native graph execution and reconstruct observer ownership from persisted facts."""

from collections import defaultdict, deque
from contextlib import aclosing
from typing import Any

from langchain_core.messages import AIMessage, InvalidToolCall, ToolCall
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import StateSnapshot
from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.context.api.context import ContextAssembler
from zeekagent.adapters.engines.langgraph.execution.api.model_observer import (
    ModelObserver,
    ObservedModelCall,
)
from zeekagent.adapters.storage.api.checkpoint_heads import namespace_heads
from zeekagent.adapters.storage.api.continuation_queue import (
    invocation_advertisements,
    invocation_history,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import CheckpointRef, Run, RunConfiguration


async def restore_observer(
    graph: CompiledStateGraph[Any, Any, Any, Any],
    run: Run,
    configuration: RunConfiguration,
    observer: ModelObserver,
    assembler: ContextAssembler,
    payload: dict[str, Any],
) -> dict[str, Any]:
    reference = CheckpointRef.model_validate(payload["checkpoint_ref"])
    if run.checkpoint_ref != reference or reference.config_digest != run.config_digest:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The continuation checkpoint changed before dispatch.",
            409,
            details={"recovery_required": True},
        )
    config: Any = {
        "configurable": {
            "thread_id": run.thread_id,
            "checkpoint_ns": reference.checkpoint_ns,
        }
    }
    state = await graph.aget_state(config, subgraphs=True)
    if state.config.get("configurable", {}).get("checkpoint_id") != reference.checkpoint_id:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The latest native checkpoint changed.",
            409,
            details={"recovery_required": True},
        )
    if (
        state.values.get("run_id"),
        state.values.get("generation"),
        state.values.get("config_digest"),
    ) != (run.id, run.generation, run.config_digest):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Native state identity changed.",
            409,
            details={"recovery_required": True},
        )
    # Failed tasks may retain the prior interrupt alongside their error. Native resume
    # values already hold that decision; only tasks currently interrupted need an answer.
    supplied = payload.get("resume_values", {})
    pending = {
        item.id
        for task in state.tasks
        if task.error is None or supplied
        for item in task.interrupts
    }
    if pending and pending != set(supplied):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Pending native interrupts require managed resume values.",
            409,
        )
    assert configuration.model_binding is not None
    prepared = await assembler.for_run(run.id, configuration.model_binding.profile)
    observer.source_ids = prepared.source_ids
    observer.message_sources = prepared.message_sources
    observer.source_aliases = prepared.source_aliases
    observer.context_diagnostics = prepared.diagnostics
    native_messages: dict[str, AIMessage] = {}

    def collect(snapshot: StateSnapshot) -> None:
        for message in snapshot.values.get("messages", []):
            if isinstance(message, AIMessage) and message.id is not None:
                if (
                    message.id not in {source.id for source in prepared.message_sources}
                    and message.id not in prepared.source_aliases
                ):
                    native_messages[message.id] = message
        for task in snapshot.tasks:
            if isinstance(task.state, StateSnapshot):
                collect(task.state)

    collect(state)
    native_messages.update(
        await invocation_messages(graph.checkpointer, run.thread_id, observer.invocation_id)
    )
    await restore_tool_owners(
        observer, run.session_id, native_messages, strict=configuration.harness is not None
    )
    return dict(config)


async def invocation_messages(
    saver: Any, thread_id: str, invocation_id: str
) -> dict[str, AIMessage]:
    """Read only the latest native state in each namespace for this admitted invocation."""
    if saver is None:
        return {}
    messages: dict[str, AIMessage] = {}
    async with aclosing(namespace_heads(saver, thread_id)) as heads:
        async for checkpoint in heads:
            values = checkpoint.checkpoint["channel_values"]
            if values.get("zeek_invocation_id") == invocation_id:
                messages.update(
                    {
                        value.id: value
                        for value in values.get("messages", [])
                        if isinstance(value, AIMessage) and value.id is not None
                    }
                )
    return messages


type CallIds = tuple[tuple[str | None, ...], tuple[str | None, ...]]


def _call_ids(message: AIMessage) -> CallIds:
    return (
        tuple(call["id"] for call in message.tool_calls),
        tuple(call["id"] for call in message.invalid_tool_calls),
    )


async def restore_tool_owners(
    observer: ModelObserver,
    session_id: str,
    native_messages: dict[str, AIMessage],
    *,
    strict: bool = False,
) -> None:
    records = await invocation_history(
        observer.journal.database, session_id, observer.invocation_id
    )
    advertisements = (
        await invocation_advertisements(
            observer.journal.database, session_id, observer.invocation_id
        )
        if records
        else {}
    )
    # Preserve first-match ordering when a provider reuses a call ID on different turns.
    matching: dict[CallIds, deque[str]] = defaultdict(deque)
    for native_id, native in native_messages.items():
        matching[_call_ids(native)].append(native_id)
    invalid_count = 0
    invalid_sources: list[JsonValue] = []
    for message in records:
        if message.attempt_id is None:
            continue
        restored = restore_tool_message(message)
        if restored is not None:
            if restored.invalid_tool_calls:
                invalid_count += len(restored.invalid_tool_calls)
                if len(invalid_sources) < 10:
                    invalid_sources.append(message.id)
            if candidates := matching.get(_call_ids(restored)):
                native_id = candidates.popleft()
                observer.source_aliases[native_id] = message.id
                native_messages.pop(native_id)
            call = ObservedModelCall(
                message.attempt_id,
                message_id=message.id,
                output=restored,
                sealed=True,
                **advertisements.get(message.attempt_id, {"reduced_tool_view": strict}),
            )
            call.completed.set()
            observer.calls["restored:" + message.attempt_id] = call
    if invalid_count:
        observer.context_diagnostics.append(
            Diagnostic(
                code="restored_invalid_tool_calls",
                severity="warning",
                message="Malformed historical tool arguments were restored as invalid calls. "
                "Their original errors remain in history; these calls are not executable.",
                details={
                    "invalid_tool_call_count": invalid_count,
                    "source_message_ids": invalid_sources,
                },
            )
        )


def restore_tool_message(message: Message) -> AIMessage | None:
    """Restore call ownership without parsing or promoting invalid argument strings."""
    calls: list[ToolCall] = []
    invalid_calls: list[InvalidToolCall] = []
    identifiers: set[str] = set()
    for block in message.content_blocks:
        if block.type != "tool_call":
            continue
        if (
            not block.tool_call_id
            or not block.tool_name
            or block.tool_call_id in identifiers
            or not isinstance(block.data, (dict, str))
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Saved tool-call metadata is invalid and cannot be restored safely. "
                "Inspect the referenced history record before continuing; "
                "the checkpoint and completed work are retained.",
                409,
                details={
                    "reason": "invalid_tool_call_history",
                    "message_id": message.id,
                    "attempt_id": message.attempt_id,
                    "recovery_required": True,
                },
            )
        identifiers.add(block.tool_call_id)
        if isinstance(block.data, str):
            invalid_calls.append(
                InvalidToolCall(
                    id=block.tool_call_id,
                    name=block.tool_name,
                    args=block.data,
                    error="Historical tool arguments were not a parsed object.",
                    type="invalid_tool_call",
                )
            )
        else:
            calls.append(
                ToolCall(
                    id=block.tool_call_id,
                    name=block.tool_name,
                    args=block.data,
                    type="tool_call",
                )
            )
    return (
        AIMessage(content="", tool_calls=calls, invalid_tool_calls=invalid_calls, id=message.id)
        if calls or invalid_calls
        else None
    )
