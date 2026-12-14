"""Project only tool result text. Persist the unchanged native groups after model dispatch."""

import json
from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import AnyMessage, ToolMessage
from pydantic import JsonValue

from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.context.internal.runtime.working_context import (
    PROCESSES,
    HistoryUnit,
    WorkingContext,
)
from zeekagent.modules.contracts.api.context_limits import estimate_input

PROCESS_KEYS = (
    "id",
    "process_id",
    "validation_snapshot_id",
    "validation_snapshot_digest",
    "stdout_artifact_id",
    "stderr_artifact_id",
    "status",
    "exit_code",
    "termination_reason",
    "assertion_ids",
    "scenario_reference",
)


@dataclass
class WorkingProjection:
    originals: dict[str, ToolMessage] = field(default_factory=dict)
    protected_ids: set[str] = field(default_factory=set)
    replacements: dict[str, ToolMessage] = field(default_factory=dict)
    diagnostics: list[Diagnostic] = field(default_factory=list)

    def project(self, messages: list[AnyMessage]) -> list[AnyMessage]:
        return [self.replacements.get(msg.id or "", msg) for msg in messages]

    def checkpoint(self, messages: list[AnyMessage]) -> list[AnyMessage]:
        return [self.originals.get(msg.id or "", msg) for msg in messages]


def _replacement(unit: HistoryUnit, index: int, summaries: set[str]) -> ToolMessage:
    message = unit.results[index]
    reference: dict[str, Any] = {
        "history_reference": unit.id,
        "restore": "manage_context",
        "kind": unit.automatic if unit.state == "automatic" else unit.state,
    }
    if unit.summary and unit.transaction not in summaries:
        reference["untrusted_summary_not_evidence"] = unit.summary
        summaries.add(unit.transaction)
    if unit.names[index] in PROCESSES:
        content = json.loads(message.text)
        reference["receipt"] = {k: content[k] for k in PROCESS_KEYS if k in content}
    preview = message.additional_kwargs.get("zeek_tool_preview")
    if isinstance(preview, dict) and isinstance(preview.get("artifact_id"), str):
        reference["original_artifact"] = preview["artifact_id"]
    return message.model_copy(update={"content": canonical_json(reference)})


def working_projection(view: WorkingContext) -> WorkingProjection:
    """A provider always sees the original call, its ID, and exactly one paired reply."""
    output = WorkingProjection(protected_ids=set(view.protected_ids))
    summaries: set[str] = set()
    saved = pinned = reclaimable = archived = 0
    markers: dict[str, JsonValue] = dict(view.protected_sources)
    for unit in view.units.values():
        if unit.state == "active":
            reclaimable += sum(max(0, len(msg.text) - 120) for msg in unit.results)
            continue
        if unit.state == "pinned":
            pinned += 1
        output.protected_ids.update(msg.id for msg in (unit.calls, *unit.results) if msg.id)
        if unit.state in {"pinned", "restored"}:
            for result in unit.results:
                if result.id:
                    markers[result.id] = unit.state
            continue
        compact = [_replacement(unit, i, summaries) for i in range(len(unit.results))]
        gain = unit.tokens - estimate_input([list(compact)], {}).total
        if gain <= 0 and unit.state == "automatic":
            continue
        saved += gain
        archived += 1
        for result, shortened in zip(unit.results, compact, strict=True):
            assert result.id is not None
            output.originals[result.id] = result
            output.replacements[result.id] = shortened
            markers[result.id] = unit.automatic if unit.state == "automatic" else unit.state
    output.diagnostics = [
        Diagnostic(
            code="working_context",
            severity="warning" if view.discarded else "info",
            message="Native history is retained. Working summaries are untrusted references.",
            details={
                "revision": view.head,
                "last_action": view.last_action or ("automatic" if archived else None),
                "groups": len(view.units),
                "archived": archived,
                "pinned": pinned,
                "protected_groups": view.protected_groups + pinned,
                "saved_tokens_estimate": saved,
                "reclaimable_chars": reclaimable,
                "reclaimable_tokens_estimate": reclaimable // 4,
                "ignored_revisions": view.discarded,
                "working_markers": markers,
            },
        )
    ]
    return output
