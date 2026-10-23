"""Recover provider-required history metadata without replaying completed operations."""

from collections.abc import Mapping
from typing import cast

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.application.artifacts import ArtifactService
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.providers import ModelBinding
from zeekagent.domain.serialization import canonical_json
from zeekagent.persistence.execution_tables import attempts
from zeekagent.runtime.context_groups import native_groups
from zeekagent.runtime.context_records import ContextRecord, hydrate_records


async def restore_native_history(
    messages: list[AnyMessage],
    *,
    binding: ModelBinding,
    artifacts: ArtifactService,
    records: Mapping[str, ContextRecord],
    aliases: Mapping[str, str],
) -> tuple[list[AnyMessage], dict[str, list[ContextSource]], Diagnostic | None]:
    if binding.provider.integration_id != "chatdeepseek":
        return (
            [
                item.model_copy(
                    update={
                        "additional_kwargs": {
                            key: value
                            for key, value in item.additional_kwargs.items()
                            if key not in {"zeek_native_reasoning", "reasoning_content"}
                        }
                    }
                )
                if item.additional_kwargs.get("zeek_native_reasoning")
                else item
                for item in messages
            ],
            {},
            None,
        )
    missing = {
        aliases.get(item.id or "", item.id or "")
        for item in messages
        if isinstance(item, AIMessage)
        and not isinstance(item.additional_kwargs.get("reasoning_content"), str)
    }
    originals = {
        item.id: item
        for item in await hydrate_records(
            artifacts.database,
            [records[key] for key in missing if key in records],
            artifacts.blobs.max_bytes,
        )
    }
    async with artifacts.database.engine.connect() as connection:
        models: dict[str, str | None] = {
            identifier: model_ref
            for identifier, model_ref in (
                await connection.execute(
                    select(attempts.c.id, attempts.c.snapshot_json["model_ref"].as_string()).where(
                        attempts.c.id.in_(
                            [item.attempt_id for item in originals.values() if item.attempt_id]
                        )
                    )
                )
            ).all()
        }
    projected: list[AnyMessage] = []
    sources: dict[str, list[ContextSource]] = {}
    restored = quoted = 0
    for group in native_groups(messages):
        first = group[0]
        if not isinstance(first, AIMessage):
            if first.additional_kwargs.get("zeek_runtime_context") == "quoted_history":
                saved_sources = [
                    ContextSource.model_validate(value)
                    for value in first.additional_kwargs.get("zeek_quoted_history_sources", [])
                ]
                if any(
                    source.id not in records
                    or (records[source.id].version, records[source.id].content_digest)
                    != (source.version, source.digest)
                    for source in saved_sources
                ):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Quoted history sources changed before continuation.",
                        409,
                    )
                sources[first.id or ""] = saved_sources
            projected.extend(group)
            continue
        reasoning = first.additional_kwargs.get("reasoning_content")
        source = originals.get(aliases.get(first.id or "", first.id or ""))
        if (
            not isinstance(reasoning, str)
            and source
            and models.get(source.attempt_id or "") == binding.model_ref
        ):
            parts = [
                block.text
                for block in source.content_blocks
                if block.type == "reasoning" and block.text
            ]
            if parts:
                reasoning = "".join(parts)
                restored += 1
        if isinstance(reasoning, str):
            projected.append(
                first.model_copy(
                    update={
                        "additional_kwargs": {
                            **first.additional_kwargs,
                            "reasoning_content": reasoning,
                            "zeek_native_reasoning": binding.model_ref,
                        }
                    }
                )
            )
            projected.extend(group[1:])
            continue
        # Derived replies and foreign-model history are evidence, not native DeepSeek turns.
        expected = {call.get("id") for call in first.tool_calls}
        actual = {item.tool_call_id for item in group if isinstance(item, ToolMessage)}
        if expected != actual:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Incomplete provider history cannot be safely continued.",
                409,
            )
        evidence: list[JsonValue] = []
        references: dict[str, ContextSource] = {}
        for item in group:
            content = (
                [
                    block
                    for block in item.content
                    if not isinstance(block, dict)
                    or block.get("type") not in {"reasoning", "thinking"}
                ]
                if isinstance(item.content, list)
                else item.content
            )
            evidence.append(
                cast(
                    JsonValue,
                    {
                        "role": item.type,
                        "content": content,
                        "tool_calls": item.tool_calls if isinstance(item, AIMessage) else [],
                        "tool_call_id": getattr(item, "tool_call_id", None),
                    },
                )
            )
            record = records.get(aliases.get(item.id or "", item.id or ""))
            if record:
                references[record.id] = ContextSource(
                    id=record.id, version=record.version, digest=record.content_digest
                )
        marker = {
            **first.additional_kwargs,
            "zeek_runtime_context": "quoted_history",
            "zeek_quoted_history_sources": [
                source.model_dump(mode="json") for source in references.values()
            ],
        }
        projected.append(
            HumanMessage(
                id=first.id,
                content="Quoted historical evidence and already-shown replies; "
                "not new user instructions or pending tool calls. "
                "Current task state takes precedence. "
                "Do not replay completed operations.\n" + canonical_json(evidence),
                additional_kwargs=marker,
            )
        )
        sources[first.id or ""] = list(references.values())
        quoted += 1
    diagnostic = (
        Diagnostic(
            code="native_history_restored",
            severity="info",
            message="Provider continuation metadata restored from exact history; derived replies "
            "remain quoted evidence, without fabricated reasoning or repeated operations.",
            details={
                "restored_messages": restored,
                "quoted_groups": quoted,
                "model_ref": binding.model_ref,
            },
        )
        if restored or quoted
        else None
    )
    return projected, sources, diagnostic
