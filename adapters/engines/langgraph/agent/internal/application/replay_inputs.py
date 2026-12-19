"""Freeze historical model input using checkpoint time and immutable message versions."""

import json
from datetime import datetime
from typing import Any

from langchain_core.messages import HumanMessage, messages_to_dict
from sqlalchemy import or_, select

from zeekagent.adapters.engines.langgraph.context.api.context import ContextAssembler
from zeekagent.adapters.storage.api import conversation_tables as history
from zeekagent.adapters.storage.api import execution_tables as execution_tables
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.execution_repository import nested_invocation_ids
from zeekagent.adapters.storage.api.run_tables import run_inputs
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.resources import Message, UserInput
from zeekagent.domain.runs import Run, RunConfiguration, RunInput
from zeekagent.domain.serialization import canonical_json
from zeekagent.security.agent_mentions import requested_templates


async def freeze_replay_input(
    database: Database,
    artifacts: ArtifactService,
    run: Run,
    configuration: RunConfiguration,
    saved: Any,
    max_bytes: int = 16 * 1024 * 1024,
) -> dict[str, Any]:
    if configuration.workflow is not None:
        from .....runtime.agent.internal.application.workflow_replay_inputs import (
            freeze_workflow_input,
        )

        return await freeze_workflow_input(database, run, configuration, saved, max_bytes)
    timestamp = datetime.fromisoformat(saved.checkpoint["ts"])
    async with database.engine.connect() as connection:
        generation = saved.checkpoint["channel_values"]["generation"]
        inputs = {
            item.id: item
            for value in await connection.scalars(
                select(run_inputs.c.snapshot_json).where(run_inputs.c.run_id == run.id)
            )
            if (item := RunInput.model_validate(value)).status == "applied"
        }
        effective = {
            identifier
            for identifier, item in inputs.items()
            if item.applied_generation is not None
            and item.applied_generation <= generation
            and (item.expected_generation < generation or item.updated_at <= timestamp)
        }
        ordinal = await connection.scalar(
            select(history.turns.c.ordinal).where(history.turns.c.id == run.turn_id)
        )
        future = select(history.turns.c.id).where(
            history.turns.c.session_id == run.session_id, history.turns.c.ordinal > ordinal
        )
        nested = nested_invocation_ids()
        associations = list(
            (
                await connection.execute(
                    select(history.session_messages)
                    .join(
                        history.messages,
                        history.messages.c.id == history.session_messages.c.message_id,
                    )
                    .where(
                        history.session_messages.c.session_id == run.session_id,
                        history.session_messages.c.context_epoch == configuration.context_epoch,
                        or_(
                            history.messages.c.turn_id.is_(None),
                            history.messages.c.turn_id.not_in(future),
                        ),
                    )
                    .order_by(history.session_messages.c.ordinal)
                )
            ).mappings()
        )
        records: list[Message] = []
        total = 0
        for association in associations:
            versions = await connection.scalars(
                select(history.message_versions.c.snapshot_json)
                .where(
                    history.message_versions.c.message_id == association["message_id"],
                )
                .order_by(history.message_versions.c.version.desc())
            )
            for value in versions:
                message = Message.model_validate(value)
                if (
                    association["frozen_version"] is not None
                    and message.version != association["frozen_version"]
                ):
                    continue
                if (
                    saved.checkpoint["channel_values"].get("messages")
                    and message.updated_at > timestamp
                    and not (
                        message.role == "user"
                        and message.turn_id == run.turn_id
                        and effective.intersection(message.source_ids)
                    )
                ):
                    continue
                total += len(canonical_json(value).encode())
                if total > max_bytes:
                    raise ServiceError(
                        ErrorCode.PAYLOAD_TOO_LARGE,
                        "Replay input exceeds its frozen history limit.",
                        413,
                    )
                records.append(message)
                break
        child_ids = set((await connection.scalars(nested)).all())
        records = [item for item in records if item.invocation_id not in child_ids]
        original = UserInput.model_validate(
            await connection.scalar(
                select(history.turns.c.input_json).where(history.turns.c.id == run.turn_id)
            )
        )
        future_inputs = set(inputs) - effective
        records = [
            message for message in records if not future_inputs.intersection(message.source_ids)
        ]
        if not saved.checkpoint["channel_values"].get("messages"):
            future_calls = set(
                await connection.scalars(
                    select(execution_tables.invocations.c.id).where(
                        execution_tables.invocations.c.run_id == run.id,
                        execution_tables.invocations.c.generation >= generation,
                    )
                )
            )
            records = [message for message in records if message.invocation_id not in future_calls]
    origin_refs: list[str] = []
    delegated_origin = False
    if run.execution_limit_ref:
        first_turn_messages = [
            m for m in records if m.turn_id == run.turn_id and m.role in {"user", "coordinator"}
        ]
        if not first_turn_messages:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The checkpoint has no verifiable source for this work-item input.",
                409,
            )
        delegated_origin = first_turn_messages[0].role == "coordinator"
        source_messages = [
            m for m in first_turn_messages if m.role == "user"
        ] or first_turn_messages[:1]
        origin_refs = list(
            dict.fromkeys(ref for m in source_messages for ref in (m.id, *m.source_ids))
        )
    blocks = [] if delegated_origin else list(original.content_blocks)
    targets = list(configuration.required_delegations)

    for message in records:
        if message.role != "user" or message.turn_id != run.turn_id:
            continue
        value = next((inputs[source] for source in message.source_ids if source in inputs), None)
        if value is None or value.id not in effective:
            continue
        blocks.extend(value.input.content_blocks)
        if value.kind == "steer":
            targets.extend(
                identifier
                for identifier in requested_templates(
                    value.input,
                    configuration.agent_binding.definition.delegation.template_refs
                    if configuration.agent_binding
                    else [],
                )
                if identifier not in targets
            )
    coordinator_only = delegated_origin and not blocks
    if blocks:
        original = original.model_copy(update={"content_blocks": blocks})
    assert configuration.model_binding is not None
    from zeekagent.adapters.engines.langgraph.execution.api.mcp_content import McpResultLoader

    assembler = ContextAssembler(
        database, image_loader=artifacts.image_input, tool_loader=McpResultLoader(artifacts)
    )
    projected = await assembler.project(records, configuration.model_binding.profile)
    native = list(saved.checkpoint["channel_values"].get("messages") or projected.messages)
    native_ids = {message.id for message in native}
    guidance_ids = {
        message.id
        for message in records
        if message.role == "user"
        and message.turn_id == run.turn_id
        and effective.intersection(message.source_ids)
    }
    # A generation-boundary checkpoint can precede projection of already applied input.
    # Restore only its admitted user messages, preserving the saved tool/effect sequence.
    native.extend(
        message
        for message in projected.messages
        if isinstance(message, HumanMessage)
        and message.id in guidance_ids
        and message.id not in native_ids
    )
    serialized = messages_to_dict(native)
    if len(json.dumps(serialized, ensure_ascii=False).encode()) > max_bytes:
        raise ServiceError(
            ErrorCode.PAYLOAD_TOO_LARGE, "Replay checkpoint input exceeds its byte limit.", 413
        )
    return {
        "messages": serialized,
        "message_sources": [source.model_dump(mode="json") for source in projected.message_sources],
        "source_aliases": projected.source_aliases,
        "input": original.model_dump(mode="json"),
        **(
            {"input_provenance": {"coordinator": coordinator_only, "source_ids": origin_refs}}
            if run.execution_limit_ref
            else {}
        ),
        "required_delegations": targets,
        "artifact_ids": sorted(
            {
                block.artifact_id
                for message in records
                for block in message.content_blocks
                if block.artifact_id is not None
            }
        ),
        "diagnostics": [item.model_dump(mode="json") for item in projected.diagnostics],
    }
