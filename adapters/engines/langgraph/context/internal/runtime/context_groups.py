"""Keep protocol exchanges intact and prioritize current file evidence."""

import json
from collections.abc import Mapping
from math import ceil

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage

from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_partition import (
    ContextGroup,
    protected_message,
)
from zeekagent.adapters.engines.langgraph.ports.api.context_limits import estimate_input
from zeekagent.adapters.storage.api.context_records import ContextRecord
from zeekagent.domain.contexts import ContextSource
from zeekagent.domain.serialization import canonical_json


def _result_state(message: ToolMessage) -> str:
    # Native dispatch can succeed while the underlying check failed or is still in progress.
    try:
        value = json.loads(message.content) if isinstance(message.content, str) else None
    except ValueError:
        value = None
    except RecursionError:
        return "pending"
    if isinstance(value, dict):
        status = value.get("status")
        reason = value.get("termination_reason")
        if (
            not isinstance(status, (str, type(None)))
            or not isinstance(reason, (str, type(None)))
            or status
            in {
                "starting",
                "running",
                "stopping",
                "recovery_required",
                "unknown",
                "pending",
                "pending_approval",
                "awaiting_input",
                "suspended",
                "blocked",
            }
            or reason == "unknown"
        ):
            return "pending"
        if (
            status in {"failed", "error", "cancelled"}
            or "exit_code" in value
            and value["exit_code"] != 0
            or reason in {"cancelled", "timeout", "budget", "error"}
        ):
            return "failed"
    return "failed" if message.status == "error" else "settled"


def unresolved_result(message: ToolMessage) -> bool:
    return _result_state(message) != "settled"


def _process_key(message: ToolMessage) -> str | None:
    """Only the recorded invocation can supersede its successful dispatch of a live process."""
    owner = message.additional_kwargs.get("zeek_tool_observation")
    if (
        not isinstance(owner, dict)
        or owner.get("tool") not in ("run_shell", "get_process")
        or not owner.get("invocation_id")
        or not isinstance(message.content, str)
        or message.status != "success"
    ):
        return None
    try:
        value = json.loads(message.content)
    except (ValueError, RecursionError):
        return None
    if not isinstance(value, dict) or value.get("status") not in (
        "starting",
        "running",
        "stopping",
        "exited",
    ):
        return None
    pid = value.get("id")
    if not isinstance(pid, str) or not pid:
        return None
    return canonical_json(
        [owner.get("run_id"), owner.get("generation"), owner["invocation_id"], pid]
    )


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
    pending: set[int] = set()
    active: dict[str, set[int]] = {}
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
                status = _result_state(result)
                process = _process_key(result)
                if process:
                    if status == "pending":
                        active.setdefault(process, set()).add(index)
                        continue
                    active.pop(process, None)
                if status == "pending":
                    pending.add(index)
                latest_outcomes[action] = (index, status != "settled")
    for outstanding in active.values():
        pending.update(outstanding)
    unresolved = pending | {index for index, failed in latest_outcomes.values() if failed}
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
