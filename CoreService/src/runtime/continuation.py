"""Restore native graph execution and reconstruct observer ownership from persisted facts."""

from typing import Any

from langchain_core.messages import AIMessage
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import StateSnapshot
from sqlalchemy import select, update

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Message
from zeekagent.domain.runs import CheckpointRef, Run, RunConfiguration
from zeekagent.persistence.continuation_tables import run_continuations
from zeekagent.persistence.conversation_tables import messages
from zeekagent.persistence.history_queries import message_view
from zeekagent.persistence.transactions import Database
from zeekagent.runtime.context import ContextAssembler
from zeekagent.runtime.model_observer import ModelObserver, ObservedModelCall


async def read_continuation(database: Database, run: Run) -> tuple[dict[str, Any] | None, int]:
    async with database.transaction() as transaction:
        row = (
            (
                await transaction.connection.execute(
                    select(run_continuations).where(run_continuations.c.run_id == run.id)
                )
            )
            .mappings()
            .one_or_none()
        )
        if row is None:
            return None, 0
        payload = row["payload"] if row["status"] == "claimed" else None
        if payload is not None and payload["generation"] != run.generation:
            await transaction.connection.execute(
                update(run_continuations)
                .where(run_continuations.c.run_id == run.id)
                .values(status="consumed")
            )
            payload = None
        return payload, row["active_origin_ms"]


async def consume_continuation(database: Database, run_id: str) -> None:
    async with database.transaction() as transaction:
        await transaction.connection.execute(
            update(run_continuations)
            .where(run_continuations.c.run_id == run_id, run_continuations.c.status == "claimed")
            .values(status="consumed")
        )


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
    await restore_tool_owners(observer, run.session_id, native_messages)
    return dict(config)


async def restore_tool_owners(
    observer: ModelObserver, session_id: str, native_messages: dict[str, AIMessage]
) -> None:
    async with observer.journal.database.engine.connect() as connection:
        records = list(
            (
                await connection.execute(
                    message_view(session_id).where(
                        messages.c.invocation_id == observer.invocation_id,
                        messages.c.role == "assistant",
                        messages.c.status == "completed",
                    )
                )
            ).scalars()
        )
    for record in records:
        message = Message.model_validate(record)
        calls = [
            {"id": block.tool_call_id, "name": block.tool_name, "args": block.data or {}}
            for block in message.content_blocks
            if block.type == "tool_call"
        ]
        if calls and message.attempt_id is not None:
            for native_id, native in list(native_messages.items()):
                if [call["id"] for call in native.tool_calls] == [call["id"] for call in calls]:
                    observer.source_aliases[native_id] = message.id
                    native_messages.pop(native_id)
                    break
            call = ObservedModelCall(
                message.attempt_id,
                message_id=message.id,
                output=AIMessage(content="", tool_calls=calls, id=message.id),
                sealed=True,
            )
            call.completed.set()
            observer.calls["restored:" + message.attempt_id] = call
