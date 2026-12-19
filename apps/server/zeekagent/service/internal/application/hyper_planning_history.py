"""Read oversized coordination history in the same authorized model route as its final plan."""

from dataclasses import dataclass, replace
from typing import Annotated

from pydantic import Field, JsonValue
from pydantic.json_schema import SkipJsonSchema

from zeekagent.adapters.engines.langgraph.execution.api.job_models import StructuredJobModel
from zeekagent.adapters.engines.langgraph.ports.api.context_limits import is_context_overflow
from zeekagent.adapters.storage.api.usage import aggregate_usage
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_drafts import draft_schema
from zeekagent.domain.hyper_planning import (
    HyperPlanningOutput,
    HyperPlanningRange,
    HyperPlanningWindow,
    HyperPlanningWindowSource,
)
from zeekagent.domain.hyper_source_text import locate_source_quote
from zeekagent.domain.jobs import HyperCoordinationJobResult
from zeekagent.domain.models import PositiveInt, StrictModel
from zeekagent.domain.resources import NonemptyString
from zeekagent.domain.runs import RunConfiguration, Usage
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.ports.api.coordinator_models import PlanningInput


class _Quote(StrictModel):
    quote: NonemptyString
    occurrence: PositiveInt | None = None
    refers_to_earlier_text: bool = False


class _Selection(StrictModel):
    quotes: list[_Quote]
    input_revision: SkipJsonSchema[PositiveInt | None] = None
    start: SkipJsonSchema[Annotated[int, Field(strict=True, ge=0)] | None] = None


class _Reading(StrictModel):
    selections: list[_Selection]


@dataclass(frozen=True, slots=True)
class _Page:
    input_revision: int
    start: int
    text: str

    def data(self) -> JsonValue:
        return {"input_revision": self.input_revision, "start": self.start, "text": self.text}


def _invalid_excerpt() -> ServiceError:
    return ServiceError(
        ErrorCode.INVALID_REQUEST,
        "The plan cites an unverified source excerpt.",
        422,
        details={"reason": "invalid_planning_excerpt"},
    )


def _window_full() -> ServiceError:
    return ServiceError(
        ErrorCode.CAPACITY_EXCEEDED,
        "The required planning evidence exceeds the model window.",
        413,
        details={"reason": "coordination_history_window_full"},
    )


def _split(pages: list[_Page]) -> tuple[list[_Page], list[_Page]]:
    if len(pages) > 1:
        middle = len(pages) // 2
        return pages[:middle], pages[middle:]
    page = pages[0]
    size = len(page.text)
    if size < 2:
        raise _window_full()
    middle = size // 2
    # Prefer a nearby line break so that independent requirements stay together.
    for separator in ("\n", " "):
        before = page.text.rfind(separator, size // 4, middle)
        after = page.text.find(separator, middle, min(size - 1, (3 * size + 3) // 4))
        cuts = [pos + 1 for pos in (before, after) if pos >= 0]
        if cuts:
            middle = min(cuts, key=lambda cut: abs(cut - middle))
            break
    return (
        [replace(page, text=page.text[:middle])],
        [replace(page, start=page.start + middle, text=page.text[middle:])],
    )


def _merge_ranges(ranges: list[HyperPlanningRange]) -> list[HyperPlanningRange]:
    spans: list[HyperPlanningRange] = []
    for item in sorted(ranges, key=lambda r: r.start):
        if spans and spans[-1].end >= item.start:
            spans[-1].end = max(spans[-1].end, item.end)
        else:
            spans.append(item)
    return spans


def _excerpts(source: PlanningInput, record: HyperPlanningWindowSource) -> list[JsonValue]:
    excerpts: list[JsonValue] = []
    previous: dict[str, tuple[int, int]] = {}
    for item in record.selected_ranges:
        quote = source.work[item.start : item.end]
        # Occurrences in the final prompt refer to the entire original, even across pages.
        position, occurrence = previous.get(quote, (-1, 0))
        while position < item.start:
            position = source.work.index(quote, position + 1)
            occurrence += 1
        previous[quote] = (position, occurrence)
        excerpts.append({"quote": quote, "occurrence": occurrence})
    return excerpts


def _record_read(
    pages: list[_Page], reading: _Reading, records: dict[int, HyperPlanningWindowSource]
) -> None:
    if len(reading.selections) != len(pages):
        raise _invalid_excerpt()
    validated = []
    for page, selection in zip(pages, reading.selections, strict=True):
        if (selection.input_revision, selection.start) not in (
            (None, None),
            (page.input_revision, page.start),
        ):
            raise _invalid_excerpt()
        spans = []
        for quote in selection.quotes:
            try:
                begin, end = locate_source_quote(page.text, quote.quote, quote.occurrence)
            except ValueError as error:
                raise _invalid_excerpt() from error
            spans.append(HyperPlanningRange(start=page.start + begin, end=page.start + end))
        validated.append((page, spans))
    for page, spans in validated:
        record = records[page.input_revision]
        record.read_ranges.append(
            HyperPlanningRange(start=page.start, end=page.start + len(page.text))
        )
        record.selected_ranges.extend(spans)


def _verify_visible(
    plan: HyperPlanningOutput, sources: list[PlanningInput], window: HyperPlanningWindow
) -> None:
    originals = {s.revision: s for s in sources}
    visible = {r.input_revision: r.selected_ranges for r in window.sources}
    if window.latest_sent_in_full:
        latest = sources[-1]
        visible[latest.revision] = [HyperPlanningRange(start=0, end=len(latest.work))]
    participants: set[int] = set()
    for claim in plan.source_assignments or []:
        source = originals.get(claim.input_revision)
        if source is None:
            raise _invalid_excerpt()
        try:
            start, end = locate_source_quote(source.work, claim.quote, claim.occurrence)
        except ValueError as error:
            raise _invalid_excerpt() from error
        if not any(r.start <= start and end <= r.end for r in visible[source.revision]):
            raise _invalid_excerpt()
        participants.update(claim.participant_indices)
    if participants != set(range(len(plan.proposals))):
        raise _invalid_excerpt()


async def plan_from_history(
    native: StructuredJobModel,
    configuration: RunConfiguration,
    instructions: str,
    sources: list[PlanningInput],
    result: HyperCoordinationJobResult,
    database_epoch: str,
) -> HyperPlanningOutput:
    window = HyperPlanningWindow(
        database_epoch=database_epoch,
        context_epoch=configuration.context_epoch,
        sources=[
            HyperPlanningWindowSource(
                input_id=s.input_id,
                input_revision=s.revision,
                projection_digest=content_digest(s.work),
            )
            for s in sources
        ],
    )
    result.history_window = window
    records = {s.input_revision: s for s in window.sources}
    usage: Usage | None = None

    def account(value: Usage) -> None:
        nonlocal usage
        usage = aggregate_usage([usage, value]) if usage is not None else value
        result.usage = usage

    async def read(pages: list[_Page], focus: list[JsonValue]) -> None:
        pending = [pages]
        lookup_hints = list(focus)
        seen_hints: set[tuple[int, str]] = set()
        while pending:
            group = pending.pop()
            prompt = (
                "Select verbatim passages for planning the current objective. Preserve independent "
                "requirements, corrections, constraints, recipients and shared dependencies. "
                "The latest excerpts identify references to look up in earlier pages. Return one "
                "selection per supplied page in the same order. Quote "
                "exact text from its page. Mark quotes that refer to earlier text. For repeats "
                "give the one-based occurrence in that page. "
                "Use an empty quotes array for background material with no bearing on this plan.\n"
                "Source pages:\n"
                + canonical_json({"latest": lookup_hints, "pages": [p.data() for p in group]})
            )
            try:
                selected, used = await native.generate(_Reading, configuration, prompt)
            except Exception as error:
                if not is_context_overflow(error):
                    raise
                left, right = _split(group)
                pending.extend((left, right))
                continue
            account(used)
            _record_read(group, selected, records)
            if pending:
                # The end of an input can correct or name material near the beginning.
                most_recent = not lookup_hints
                for source_page, selection in zip(group, selected.selections, strict=True):
                    for quote in selection.quotes:
                        key = (source_page.input_revision, quote.quote)
                        if key not in seen_hints and (most_recent or quote.refers_to_earlier_text):
                            seen_hints.add(key)
                            lookup_hints.append({"input_revision": key[0], "quote": key[1]})
        for revision in {p.input_revision for p in pages}:
            record = records[revision]
            record.read_ranges.sort(key=lambda r: r.start)
            record.selected_ranges = _merge_ranges(record.selected_ranges)

    latest = sources[-1]
    await read([_Page(latest.revision, 0, latest.work)], [])
    latest_excerpts = _excerpts(latest, records[latest.revision])
    if len(sources) > 1:
        await read([_Page(s.revision, 0, s.work) for s in sources[:-1]], latest_excerpts)
    rows: list[JsonValue] = [
        {
            "input_revision": s.revision,
            "excerpts": _excerpts(s, records[s.revision]),
            **({"file_designations": s.designations} if s.designations else {}),
        }
        for s in sources
    ]
    guidance = (
        "Earlier user text may be supplied as exact excerpts from a versioned original. "
        "Their occurrence is counted in that whole original. Cite only visible user words and "
        "ground every proposal. File designations identify authorized material.\nUser messages:\n"
    )

    async def propose(messages: list[JsonValue], *, latest_in_full: bool) -> HyperPlanningOutput:
        draft, used = await native.generate(
            draft_schema(len(sources)),
            configuration,
            instructions + guidance + canonical_json(messages),
        )
        account(used)
        plan = draft.bind({source.revision: source.work for source in sources})
        window.latest_sent_in_full = latest_in_full
        _verify_visible(plan, sources, window)
        return plan

    if len(sources) > 1:
        full: JsonValue = {
            "input_revision": latest.revision,
            "text": latest.work + latest.designations,
        }
        try:
            return await propose([*rows[:-1], full], latest_in_full=True)
        except Exception as error:
            if not is_context_overflow(error):
                raise
    try:
        return await propose(rows, latest_in_full=False)
    except Exception as error:
        if not is_context_overflow(error):
            raise
        raise _window_full() from error
