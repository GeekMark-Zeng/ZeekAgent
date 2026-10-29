"""Keep protocol exchanges intact and prioritize current file evidence."""

from collections.abc import Mapping
from math import ceil

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.context.internal.runtime.context_partition import (
    ContextGroup,
    protected_message,
)
from zeekagent.modules.context.internal.runtime.context_records import ContextRecord
from zeekagent.modules.contracts.api.context_limits import estimate_input


def native_groups(messages: list[AnyMessage]) -> list[list[AnyMessage]]:
    groups: list[list[AnyMessage]] = []
    for message in messages:
        if isinstance(message, ToolMessage) and groups and isinstance(groups[-1][0], AIMessage):
            if groups[-1][0].tool_calls:
                groups[-1].append(message)
                continue
        groups.append([message])
    return groups


def growth_samples(messages: list[AnyMessage]) -> list[int]:
    return [
        estimate_input([list(group)], {}).total
        for group in native_groups(messages)
        if not protected_message(group[0], messages)
        and not group[0].additional_kwargs.get("zeek_summary_artifact")
    ]


def observed_summary_ratio(messages: list[AnyMessage]) -> float:
    ratios = []
    for message in messages:
        original = message.additional_kwargs.get("zeek_summary_original_tokens")
        if (
            type(original) is not int
            or original <= 0
            or message.additional_kwargs.get("zeek_summary_index")
        ):
            continue
        ratio = estimate_input([[message]], {}).total / original
        if 0 < ratio < 1:
            ratios.append(ratio)
    recent = sorted(ratios[-8:])
    return recent[ceil(len(recent) * 0.75) - 1] if recent else 0.2


def identify_groups(
    messages: list[AnyMessage],
    records: Mapping[str, ContextRecord],
    aliases: Mapping[str, str],
    source_groups: Mapping[str, list[ContextSource]],
    current_turn_id: str,
) -> tuple[list[list[AnyMessage]], tuple[ContextGroup, ...], dict[str, list[ContextSource]]]:
    groups = native_groups(messages)
    latest_paths: dict[str, int] = {}
    latest_outcomes: dict[str, tuple[int, bool]] = {}
    paths: dict[int, set[str]] = {}
    for index, group in enumerate(groups):
        first = group[0]
        if not isinstance(first, AIMessage):
            continue
        results = {item.tool_call_id: item for item in group if isinstance(item, ToolMessage)}
        for call in first.tool_calls:
            path = call["args"].get("path")
            if isinstance(path, str):
                latest_paths[path] = index
                paths.setdefault(index, set()).add(path)
            result = results.get(call.get("id") or "")
            if result is not None:
                action = canonical_json({"name": call["name"], "args": call["args"]})
                latest_outcomes[action] = (index, result.status == "error")
    unresolved = {index for index, failed in latest_outcomes.values() if failed}
    identities: list[ContextGroup] = []
    sources: dict[str, list[ContextSource]] = {}
    for index, group in enumerate(groups):
        key = str(index)
        references: dict[tuple[str, int, str], ContextSource] = {}
        complete_sources = True
        for message in group:
            identifier = aliases.get(message.id or "", message.id or "")
            record = records.get(identifier)
            complete_sources = complete_sources and bool(
                record is not None or source_groups.get(message.id or "")
            )
            if record is not None:
                source = ContextSource(
                    id=record.id, version=record.version, digest=record.content_digest
                )
                references[(source.id, source.version, source.digest)] = source
            for source in source_groups.get(message.id or "", []):
                references[(source.id, source.version, source.digest)] = source
        sources[key] = list(references.values())
        turns = tuple(
            dict.fromkeys(
                records[source.id].turn_id or current_turn_id
                for source in sources[key]
                if source.id in records
            )
        ) or (current_turn_id,)
        first = group[0]
        calls = first.tool_calls if isinstance(first, AIMessage) else []
        complete = not calls or (
            {call.get("id") for call in calls}
            == {item.tool_call_id for item in group if isinstance(item, ToolMessage)}
        )
        identities.append(
            ContextGroup(
                key,
                turns,
                estimate_input([list(group)], {}).total,
                user_input=protected_message(first, messages),
                protected=not complete
                or not complete_sources
                or not references
                or index in unresolved,
                summary=bool(first.additional_kwargs.get("zeek_summary_artifact")),
                relevance=2
                if any(latest_paths[path] == index for path in paths.get(index, ()))
                else 0,
            )
        )
    return groups, tuple(identities), sources
