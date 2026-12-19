"""Project settled text while retaining native messages in the execution checkpoint."""

import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from heapq import nlargest
from typing import Any

from langchain_core.messages import AIMessage, AnyMessage, ToolMessage
from pydantic import JsonValue

from zeekagent.adapters.engines.langgraph.context.internal.runtime.working_context import (
    PROCESSES,
    HistoryUnit,
    WorkingContext,
)
from zeekagent.adapters.engines.langgraph.ports.api.context_limits import estimate_input
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import canonical_json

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


@dataclass(frozen=True)
class Candidate:
    group: str
    category: str
    source_ids: tuple[str, ...]
    characters: int

    @property
    def potential(self) -> int:
        return self.characters // 4


@dataclass
class WorkingProjection:
    originals: dict[str, ToolMessage | AIMessage] = field(default_factory=dict)
    protected_ids: set[str] = field(default_factory=set)
    replacements: dict[str, ToolMessage | AIMessage] = field(default_factory=dict)
    diagnostics: list[Diagnostic] = field(default_factory=list)
    candidates: list[Candidate] = field(default_factory=list)
    checked_boundary: bool = False

    def inventory(self, messages: Sequence[AnyMessage]) -> list[Candidate]:
        # Capacity compaction may have replaced some active results since the view was built.
        if not self.candidates:
            return []
        present = {
            item.id
            for item in messages
            if item.id and not item.additional_kwargs.get("zeek_inline_material")
        }
        return [row for row in self.candidates if present.issuperset(row.source_ids)]

    def describe(self, messages: Sequence[AnyMessage]) -> list[Candidate]:
        if not self.diagnostics:
            return []
        rows = self.inventory(messages)
        details = self.diagnostics[0].details
        # A provider overflow can dispatch again with fewer categories in the same request.
        for key in {row.category for row in self.candidates}:
            details.pop(f"reclaimable_{key}", None)
        categories: dict[str, int] = {}
        for row in rows:
            key = f"reclaimable_{row.category}"
            categories[key] = categories.get(key, 0) + row.potential
        details["reclaimable_chars"] = sum(row.characters for row in rows)
        details["reclaimable_tokens_estimate"] = sum(categories.values())
        details.update(categories)
        return rows

    def repeated_groups(
        self, messages: Sequence[AnyMessage], rows: Sequence[Candidate], sent: dict[str, int]
    ) -> str:
        """Offer a one-time choice after three consecutive inputs, even with a large window."""
        if not messages or not isinstance(messages[-1], ToolMessage) or not sent:
            return ""
        repeated = nlargest(
            3,
            (row for row in rows if sent.get(row.group) == 3),
            key=lambda row: row.potential,
        )
        if not repeated:
            return ""
        lines = ", ".join(f"{row.group} {row.category} ~{row.potential}" for row in repeated)
        revision = self.diagnostics[0].details["revision"]
        return (
            f"manage_context revision {revision}; repeated groups (3 prior inputs, "
            f"estimated tokens per input): {lines}. "
            "Cleanup costs a turn. Archive or summarize only finished work with many turns "
            "left. Keep useful evidence."
        )

    def directory(self, messages: Sequence[AnyMessage]) -> str:
        if not self.diagnostics:
            return ""
        details = self.diagnostics[0].details
        largest = nlargest(3, self.inventory(messages), key=lambda row: row.potential)
        if not largest:
            return ""
        lines = ", ".join(f"{row.group} {row.category} ~{row.potential}" for row in largest)
        return (
            f"manage_context revision {details['revision']}; largest active groups: {lines}. "
            "Optional: archive only finished work, pin needed sources or inspect for details."
        )

    def latest_group(self, messages: Sequence[AnyMessage]) -> str:
        """Offer a handle once, while the model can identify a large result by position."""
        if not (messages and self.candidates and self.diagnostics):
            return ""
        last = messages[-1]
        row = self.candidates[-1]
        if (
            not isinstance(last, ToolMessage)
            or last.id not in row.source_ids
            or last.additional_kwargs.get("zeek_inline_material")
        ):
            return ""
        if row.potential < 1024 or not set(row.source_ids).issubset(m.id for m in messages):
            return ""
        revision = self.diagnostics[0].details["revision"]
        return (
            f"manage_context revision {revision}; latest group: "
            f"{row.group} {row.category} ~{row.potential}. "
            "Keep by default; optionally pin, summarize or archive after use."
        )

    def project(self, messages: list[AnyMessage]) -> list[AnyMessage]:
        return [self.replacements.get(msg.id or "", msg) for msg in messages]

    def checkpoint(self, messages: list[AnyMessage]) -> list[AnyMessage]:
        return [self.originals.get(msg.id or "", msg) for msg in messages]


def _replacement(unit: HistoryUnit, index: int, summaries: set[str]) -> ToolMessage | AIMessage:
    message = unit.results[index]
    reference: dict[str, Any] = {
        "history_reference": unit.id,
        "restore": "manage_context",
        "kind": unit.automatic if unit.state == "automatic" else unit.state,
    }
    if unit.summary and unit.transaction not in summaries:
        reference["untrusted_summary_not_evidence"] = unit.summary
        summaries.add(unit.transaction)
    if unit.names and unit.names[index] in PROCESSES:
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
    saved = pinned = archived = phase_archived = 0
    output.checked_boundary = view.checked_boundary
    markers: dict[str, JsonValue] = dict(view.protected_sources)
    for unit in view.units.values():
        if unit.state == "active":
            chars = sum(max(0, len(msg.text) - 120) for msg in unit.results)
            if chars:
                output.candidates.append(
                    Candidate(
                        unit.id, unit.category, tuple(m.id or "" for m in unit.results), chars
                    )
                )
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
        phase_archived += int(unit.automatic == "checked_phase" and unit.state == "automatic")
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
                "phase_archived": phase_archived,
                "pinned": pinned,
                "protected_groups": view.protected_groups + pinned,
                "saved_tokens_estimate": saved,
                "ignored_revisions": view.discarded,
                "working_markers": markers,
            },
        )
    ]
    return output
