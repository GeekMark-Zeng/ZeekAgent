"""Durable scope revisions share input and effect admission boundaries."""

from typing import Any

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    message_versions,
    messages,
    turns,
)
from zeekagent.adapters.storage.internal.persistence.history_queries import coordinator_started_turn
from zeekagent.adapters.storage.internal.persistence.run_tables import (
    run_inputs,
    runs,
    task_constraints,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import Run
from zeekagent.domain.task_constraints import (
    ScopeInput,
    TaskConstraintProposal,
    TaskConstraintState,
    TaskRestriction,
)


def scope_id(run: Run) -> str:
    # Retries retain their turn even when no development execution was configured.
    return run.development_id or "turn:" + run.turn_id


async def read_scope(connection: AsyncConnection, identity: str) -> TaskConstraintState | None:
    value = await connection.scalar(
        select(task_constraints.c.snapshot_json).where(task_constraints.c.scope_id == identity)
    )
    return TaskConstraintState.model_validate(value) if value is not None else None


async def save_scope(connection: AsyncConnection, state: TaskConstraintState) -> None:
    await connection.execute(
        update(task_constraints)
        .where(task_constraints.c.scope_id == state.scope_id)
        .values(snapshot_json=state.model_dump(mode="json"))
    )


async def accept_scope_input(connection: AsyncConnection, run: Run, source: ScopeInput) -> None:
    identity = scope_id(run)
    state = await read_scope(connection, identity)
    if state is None:
        if source.kind == "user_excerpt":
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The native task scope is unavailable.", 409
            )
        if source.kind != "turn":
            return
        state = TaskConstraintState(scope_id=identity)
        await connection.execute(
            insert(task_constraints).values(
                scope_id=identity,
                session_id=run.session_id,
                snapshot_json=state.model_dump(mode="json"),
            )
        )
    if (
        run.execution_limit_ref
        and source.kind == "turn"
        and await coordinator_started_turn(connection, run.session_id, source.id)
    ):
        return
    if not any((item.kind, item.id) == (source.kind, source.id) for item in state.inputs):
        state.inputs.append(source)
        state.sequence += 1
        await save_scope(connection, state)


async def input_texts(connection: AsyncConnection, state: TaskConstraintState) -> list[str]:
    result = []
    for source in state.inputs[state.processed :]:
        if source.kind == "turn":
            value = await connection.scalar(
                select(turns.c.input_json).where(turns.c.id == source.id)
            )
        elif source.kind == "user_excerpt":
            snapshot = message_versions.c.snapshot_json
            value = await connection.scalar(
                select(snapshot)
                .join(messages, messages.c.id == message_versions.c.message_id)
                .join(runs, runs.c.turn_id == messages.c.turn_id)
                .where(
                    runs.c.id == source.run_id,
                    runs.c.session_id == messages.c.owner_session_id,
                    messages.c.id == source.id,
                    messages.c.role == "user",
                    message_versions.c.version == 1,
                    snapshot["role"].as_string() == "user",
                    snapshot["content_blocks"][0]["data"]["kind"].as_string()
                    == "coordination_source_excerpt",
                )
            )
        else:
            saved = await connection.scalar(
                select(run_inputs.c.snapshot_json).where(run_inputs.c.id == source.id)
            )
            value = saved.get("input") if isinstance(saved, dict) else None
        if not isinstance(value, dict):
            raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Scope input is unavailable.", 409)
        result.append(
            "\n".join(
                block.get("text", "")
                for block in value.get("content_blocks", [])
                if block.get("type") == "text"
            )
        )
    return result


async def apply_proposal(
    connection: AsyncConnection,
    expected: TaskConstraintState,
    proposal: TaskConstraintProposal,
) -> TaskConstraintState:
    state = await read_scope(connection, expected.scope_id)
    if state is None or (state.sequence, state.revision) != (expected.sequence, expected.revision):
        raise ServiceError(
            ErrorCode.VERSION_CONFLICT, "New input superseded this scope decision.", 409
        )
    if proposal.action in {"restrict", "release"}:
        if not any(proposal.evidence in text for text in await input_texts(connection, state)):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "Scope evidence is not user input.", 403
            )
    if proposal.action == "keep" and state.question_sequence > state.processed:
        proposal = TaskConstraintProposal(
            action="clarify",
            evidence="",
            write_scope=None,
            release_ids=[],
            question="The file scope is still unclear. Specify the exact files or directories "
            "and exclusions, or explicitly withdraw the requested restriction.",
        )
    if proposal.action == "release":
        known = {item.id for item in state.restrictions}
        if (
            not proposal.release_ids
            and state.question_sequence <= state.processed
            or not set(proposal.release_ids) <= known
        ):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST, "Select existing restrictions to release.", 422
            )
        state.restrictions = [
            item for item in state.restrictions if item.id not in proposal.release_ids
        ]
    state.revision += 1
    if proposal.write_scope is not None:
        state.restrictions.append(
            TaskRestriction(
                id=state.revision,
                source_ids=[item.id for item in state.inputs[state.processed :]],
                evidence=proposal.evidence,
                write_scope=proposal.write_scope,
            )
        )
    state.question = proposal.question if proposal.action == "clarify" else ""
    state.question_id = ""
    if state.question:
        state.question_sequence = state.sequence
    else:
        state.processed = state.sequence
    await save_scope(connection, state)
    return state


def scope_notice(state: TaskConstraintState) -> dict[str, Any]:
    return {
        "revision": state.revision,
        "acceptance_revision": state.acceptance_revision,
        "pending": state.pending,
        **({"superseded_assignments": state.steering_tasks} if state.steering_tasks else {}),
        "restrictions": [
            {"id": item.id, "write_scope": item.write_scope.model_dump(mode="json")}
            for item in state.restrictions
        ],
    }
