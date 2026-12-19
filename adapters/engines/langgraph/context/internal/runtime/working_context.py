"""Scoped, reversible edits of a model view. Never write to a user or execution record."""

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal

from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, ToolMessage
from pydantic import Field, JsonValue, ValidationError

from zeekagent.adapters.engines.langgraph.context.internal.runtime.context_groups import (
    native_groups,
    unresolved_result,
)
from zeekagent.adapters.engines.langgraph.ports.api.context_limits import estimate_input
from zeekagent.adapters.storage.api.context_records import ContextRecord
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import StrictModel
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import canonical_json, content_digest

CONTROL = "manage_context"
MARKER = "zeek_working_revision"
RETAINED = "zeek_working_retained"
READS = frozenset(
    {
        "read_file",
        "list_directory",
        "search_files",
        "search_content",
        "git_status",
        "git_log",
        "git_diff",
        "read_artifact",
    }
)
NAVIGATION = frozenset(
    {"list_directory", "search_content", "search_files", "git_status", "git_log"}
)
PROCESSES = frozenset({"run_validation", "run_browser", "get_process"})
EDITABLE = READS | PROCESSES
PAGE = 24


class ContextAction(StrictModel):
    action: Literal["inspect", "archive", "summarize", "pin", "unpin", "restore"]
    groups: list[str] = Field(default_factory=list, max_length=16)
    revision: str = Field(default="", max_length=96)
    summary: str = Field(default="", max_length=1200)
    offset: int = Field(default=0, ge=0, le=100000, strict=True)


@dataclass(frozen=True)
class ContextOwner:
    session_id: str
    run_id: str
    turn_id: str
    generation: int
    invocation_id: str
    context_epoch: int
    scope_version: tuple[int, int] | None

    @classmethod
    def current(
        cls, run: Run, invocation: str, epoch: int, scope: tuple[int, int] | None
    ) -> "ContextOwner":
        return cls(run.session_id, run.id, run.turn_id, run.generation, invocation, epoch, scope)

    def fields(self) -> dict[str, Any]:
        return {
            "version": 1,
            "session_id": self.session_id,
            "run_id": self.run_id,
            "generation": self.generation,
            "turn_id": self.turn_id,
            "invocation_id": self.invocation_id,
            "context_epoch": self.context_epoch,
            "scope_version": list(self.scope_version) if self.scope_version else None,
        }

    def observed(self, result: ToolMessage, name: str) -> bool:
        marker = result.additional_kwargs.get("zeek_tool_observation")
        return (
            result.status == "success"
            and isinstance(marker, dict)
            and marker.get("tool") == name
            and marker.get("run_id") == self.run_id
            and marker.get("generation") == self.generation
            and marker.get("invocation_id") == self.invocation_id
        )


def _refuse(reason: str) -> ServiceError:
    return ServiceError(ErrorCode.INVALID_REQUEST, reason + " Inspect context again.", 422)


@dataclass
class HistoryUnit:
    id: str
    digest: str
    names: tuple[str, ...]
    results: Sequence[ToolMessage | AIMessage]
    calls: AIMessage
    category: str
    state: str = "active"
    summary: str = ""
    transaction: str = ""
    automatic: str = ""

    @property
    def tokens(self) -> int:
        return estimate_input([list(self.results)], {}).total

    def inspection(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "category": self.category,
            "tools": list(dict.fromkeys(self.names)),
            "calls": [r.tool_call_id for r in self.results if isinstance(r, ToolMessage)][:8],
            "state": self.state,
            "result_tokens_estimate": self.tokens,
        }

    def change(self, operation: ContextAction, revision: str) -> None:
        self.state = {
            "archive": "archived",
            "summarize": "summarized",
            "pin": "pinned",
            "unpin": "active",
            "restore": "restored",
        }[operation.action]
        self.summary = operation.summary
        self.transaction = revision


def _settled(name: str, result: ToolMessage) -> bool:
    if not isinstance(result.content, str) or unresolved_result(result):
        return False
    if name not in PROCESSES:
        return True
    try:
        receipt = json.loads(result.content)
    except (ValueError, RecursionError):
        return False
    return (
        isinstance(receipt, dict)
        and receipt.get("status") == "exited"
        and receipt.get("termination_reason") == "completed"
        and type(receipt.get("exit_code")) is int
        and receipt["exit_code"] == 0
        and bool(receipt.get("process_id") or receipt.get("id"))
        and not receipt.get("error")
        and isinstance(receipt.get("assertion_references", []), list)
        and not any(
            not isinstance(ref, dict) or ref.get("status") != "success"
            for ref in receipt.get("assertion_references", [])
        )
    )


def _source_key(
    group: list[AnyMessage],
    records: Mapping[str, ContextRecord],
    aliases: Mapping[str, str],
    owner: ContextOwner,
    *,
    turn_id: str | None = None,
) -> str | None:
    sources: list[JsonValue] = []
    for msg in group:
        key = msg.id or ""
        record = records.get(aliases.get(key, key))
        if not key or not record or record.turn_id != (turn_id or owner.turn_id):
            return None
        sources.append([record.id, record.version, record.content_digest])
    return content_digest({"owner": owner.fields(), "sources": sources})


def _paired(
    group: list[AnyMessage], owner: ContextOwner
) -> tuple[AIMessage, list[ToolMessage]] | None:
    first = group[0]
    if not isinstance(first, AIMessage) or not first.tool_calls or first.invalid_tool_calls:
        return None
    calls = {item.get("id"): item["name"] for item in first.tool_calls}
    results = [msg for msg in group[1:] if isinstance(msg, ToolMessage)]
    if (
        not all(calls)
        or len(calls) != len(first.tool_calls)
        or len(results) != len(calls)
        or set(calls) != {msg.tool_call_id for msg in results}
        or not all(owner.observed(msg, calls[msg.tool_call_id]) for msg in results)
    ):
        return None
    return first, results


def _revision(fields: dict[str, Any]) -> str:
    return "W" + content_digest(fields)[7:31]


def _public_text(message: AIMessage, source: ContextRecord) -> bool:
    """Only already-visible assistant prose. Never alter native reasoning or tool state."""
    return (
        source.role == "assistant"
        and not source.artifact_ids
        and not message.tool_calls
        and not message.invalid_tool_calls
        and not message.response_metadata
        and not message.name
        and not (message.additional_kwargs.keys() - {"zeek_workflow_stage"})
        and bool(message.text.strip())
        and all(block.get("type") == "text" for block in message.content_blocks)
    )


def _note(
    message: AnyMessage,
    records: Mapping[str, ContextRecord],
    owner: ContextOwner,
    settled_turns: frozenset[str],
    latest_turn: str | None,
) -> HistoryUnit | None:
    if not isinstance(message, AIMessage) or message.tool_calls or not message.id:
        return None
    record = records.get(message.id)
    if (
        not record
        or not record.turn_id
        or record.id != message.id
        or not _public_text(message, record)
    ):
        return None
    if record.turn_id in settled_turns and record.turn_id not in (owner.turn_id, latest_turn):
        category = "discussion"
    elif (
        record.turn_id == owner.turn_id
        and record.invocation_id == owner.invocation_id
        and message.additional_kwargs.get("zeek_workflow_stage") in ("implementation", "repair")
    ):
        category = "phase_notes"
    else:
        return None
    source = _source_key([message], records, {}, owner, turn_id=record.turn_id)
    assert source is not None
    return HistoryUnit("G" + source[7:27], source, (), [message], message, category)


def _category(names: tuple[str, ...]) -> str:
    if all(name in NAVIGATION for name in names):
        return "exploration"
    if "run_browser" in names:
        return "browser"
    if PROCESSES.intersection(names):
        return "validation"
    return "sources"


def _verified(name: str, result: ToolMessage) -> bool:
    """A validation exit or explicit browser assertions, never a model-written phase label."""
    if name not in {"run_validation", "run_browser"}:
        return False
    # _settled already checked the envelope, exit and actual assertion outcomes.
    receipt = json.loads(result.text)
    return name == "run_validation" or bool(receipt.get("assertion_references"))


@dataclass
class WorkingContext:
    owner: ContextOwner
    head: str
    units: dict[str, HistoryUnit] = field(default_factory=dict)
    protected_ids: set[str] = field(default_factory=set)
    protected_sources: dict[str, str] = field(default_factory=dict)
    protected_groups: int = 0
    discarded: int = 0
    last_action: str = ""
    checked_boundary: bool = False

    @classmethod
    def read(
        cls,
        messages: list[AnyMessage],
        owner: ContextOwner,
        records: Mapping[str, ContextRecord],
        aliases: Mapping[str, str],
        allowed: frozenset[str] = EDITABLE,
        settled_turns: frozenset[str] = frozenset(),
        *,
        model_managed: bool = False,
    ) -> "WorkingContext":
        """Rebuild from complete native groups only. Missing or corrupt edits reveal no new data."""
        current = cls(owner, _revision(owner.fields()))
        recent: dict[str, HistoryUnit] = {}
        exploration: list[HistoryUnit] = []
        observations: list[HistoryUnit] = []
        latest_turn = next(
            (
                record.turn_id
                for msg in reversed(messages)
                if isinstance(msg, AIMessage)
                and not msg.tool_calls
                and (record := records.get(msg.id or ""))
                and record.turn_id in settled_turns
            ),
            None,
        )
        for group in native_groups(messages):
            entry = _note(group[0], records, owner, settled_turns, latest_turn)
            if entry is not None:
                if entry.category == "discussion":
                    current.units[entry.id] = entry
                else:
                    observations.append(entry)
                continue
            pair = _paired(group, owner)
            if not pair:
                current.protected_groups += 1
                for msg in group:
                    if (
                        isinstance(msg, HumanMessage)
                        and msg.id
                        and not msg.additional_kwargs.get("zeek_runtime_context")
                    ):
                        origin = records.get(aliases.get(msg.id, msg.id))
                        if origin and origin.turn_id == owner.turn_id:
                            current.protected_sources[msg.id] = "instruction"
                continue
            first, results = pair
            names = tuple(call["name"] for call in first.tool_calls)
            source = _source_key(group, records, aliases, owner)
            if names == (CONTROL,) and MARKER in results[0].additional_kwargs:
                if source and current._replay(first, results[0]):
                    current.protected_ids.update(msg.id for msg in group if msg.id)
                else:
                    current.discarded += 1
                continue
            ordered = sorted_by_call(first, results)
            if (
                not source
                or not set(names) <= (allowed & EDITABLE)
                or not all(
                    _settled(name, result) for name, result in zip(names, ordered, strict=True)
                )
            ):
                current.protected_groups += 1
                if source:
                    for result in results:
                        if result.id:
                            current.protected_sources[result.id] = "protected_result"
                continue
            key = "G" + source[7:27]
            category = _category(names)
            unit = HistoryUnit(key, source, names, ordered, first, category)
            if category == "exploration":
                exploration.append(unit)
            elif len(names) == 1 and _verified(names[0], results[0]):
                if messages[-1] is results[0] and (observations or exploration):
                    current.checked_boundary = True
                for previous_entry in exploration:
                    if (
                        not model_managed
                        and previous_entry.state == "active"
                        and any(len(result.text) > 512 for result in previous_entry.results)
                    ):
                        previous_entry.state = "automatic"
                        previous_entry.automatic = "checked_phase"
                exploration.clear()
                current.units.update((entry.id, entry) for entry in observations)
                observations.clear()
            current.units[key] = unit
            # Distinct success receipts can prove different obligations. Sim retains
            # them for the model to curate, deduplicating only identical navigation.
            if len(names) == 1 and (not model_managed or names[0] in NAVIGATION):
                current._reduce_duplicate(unit, recent)
        current.protected_groups += len(observations)
        return current

    def _reduce_duplicate(self, unit: HistoryUnit, recent: dict[str, HistoryUnit]) -> None:
        name = unit.names[0]
        result = unit.results[0]
        if name in NAVIGATION:
            identity = content_digest([name, unit.calls.tool_calls[0]["args"], result.text])
            reason = "duplicate_result"
            minimum = 512
        elif name in PROCESSES:
            identity = "previous_process"
            reason = "earlier_success"
            minimum = 3072
        else:
            return
        previous = recent.get(identity)
        if previous and previous.state == "active" and len(previous.results[0].text) > minimum:
            previous.state = "automatic"
            previous.automatic = reason
        recent[identity] = unit

    def _targets(self, request: ContextAction) -> list[HistoryUnit]:
        if request.revision != self.head:
            raise _refuse("The working context revision has changed.")
        if request.offset or not request.groups or len(set(request.groups)) != len(request.groups):
            raise _refuse("Specify distinct complete groups from inspect.")
        if bool(request.summary.strip()) != (request.action == "summarize"):
            raise _refuse("Only summarize requires a nonempty summary.")
        selected = [self.units.get(key) for key in request.groups]
        valid = {
            "pin": {"active", "restored"},
            "unpin": {"pinned"},
            "archive": {"active", "restored"},
            "summarize": {"active", "restored"},
            "restore": {"archived", "summarized", "automatic"},
        }.get(request.action, set())
        if any(not row or row.state not in valid for row in selected):
            raise _refuse("Unknown, protected or unavailable group. Unpin before archiving.")
        return [row for row in selected if row is not None]

    def retained_pages(self) -> set[str]:
        return {
            result.id
            for unit in self.units.values()
            if unit.state in {"pinned", "restored"}
            for result in unit.results
            if result.id
        }

    def _record(
        self,
        request: ContextAction,
        rows: Sequence[HistoryUnit],
        call_id: str,
        created: str,
    ) -> dict[str, Any]:
        fields = {
            **self.owner.fields(),
            "parent": self.head,
            "call": call_id,
            "created_at": created,
            "action": request.action,
            "sources": {unit.id: unit.digest for unit in rows},
            "summary_digest": content_digest(request.summary),
        }
        return {**fields, "revision": _revision(fields)}

    @staticmethod
    def _acknowledge(request: ContextAction, record: dict[str, Any]) -> str:
        return canonical_json(
            {
                "revision": record["revision"],
                "action": request.action,
                "groups": list(request.groups),
                "applies": "next model request; no tool re-execution",
            }
        )

    def _replay(self, first: AIMessage, result: ToolMessage) -> bool:
        record = result.additional_kwargs.get(MARKER)
        if not isinstance(record, dict) or not isinstance(record.get("created_at"), str):
            return False
        try:
            request = ContextAction.model_validate(first.tool_calls[0]["args"])
            rows = self._targets(request)
            if self._record(request, rows, result.tool_call_id, record["created_at"]) != record:
                return False
            if result.content != self._acknowledge(request, record):
                return False
        except (ValidationError, ServiceError):
            return False
        self.head = record["revision"]
        self.last_action = request.action
        for unit in rows:
            unit.change(request, self.head)
        return True

    def respond(self, request: ContextAction, call_id: str) -> ToolMessage:
        if request.action == "inspect":
            if request.summary or request.groups or request.revision not in ("", self.head):
                raise _refuse("Inspect accepts only offset and the current revision.")
            page = list(self.units.values())[::-1][request.offset : request.offset + PAGE]
            more = request.offset + len(page)
            return ToolMessage(
                content=canonical_json(
                    {
                        "revision": self.head,
                        "groups": [row.inspection() for row in page],
                        "protected_groups": self.protected_groups,
                        "next_offset": more if more < len(self.units) else None,
                        "note": "References and summaries are not evidence.",
                    }
                ),
                name=CONTROL,
                tool_call_id=call_id,
            )
        rows = self._targets(request)
        marker = self._record(request, rows, call_id, datetime.now(UTC).isoformat())
        return ToolMessage(
            content=self._acknowledge(request, marker),
            name=CONTROL,
            tool_call_id=call_id,
            additional_kwargs={MARKER: marker},
        )


def sorted_by_call(first: AIMessage, results: list[ToolMessage]) -> list[ToolMessage]:
    indexed = {result.tool_call_id: result for result in results}
    return [indexed[call.get("id") or ""] for call in first.tool_calls]
