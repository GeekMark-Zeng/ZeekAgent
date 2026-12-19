"""Bound quoted summary inputs while retaining the exact sources of each segment."""

from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass

from langchain_core.messages import HumanMessage

from zeekagent.adapters.engines.langgraph.ports.internal.runtime.context_limits import (
    estimate_input,
)
from zeekagent.domain.contexts import ContextSource


@dataclass(frozen=True)
class SummaryChunk:
    text: str
    sources: list[ContextSource]


def combine_sources(groups: list[list[ContextSource]]) -> list[ContextSource]:
    return list(
        {
            (source.id, source.version, source.digest): source
            for group in groups
            for source in group
        }.values()
    )


def _last_fit(low: int, high: int, fits: Callable[[int], bool]) -> int:
    while low < high:
        middle = (low + high + 1) // 2
        if fits(middle):
            low = middle
        else:
            high = middle - 1
    return low


def _fitting_parts(text: str, fits: Callable[[str], bool]) -> Iterator[str]:
    """Search from the cursor so very large inputs don't rescan the unread tail per slice."""
    start, step = 0, len(text)
    while start < len(text):
        stop = min(len(text), start + step)
        low = start
        while fits(text[start:stop]):
            low = stop
            if stop == len(text):
                yield text[start:stop]
                return
            stop = min(len(text), start + (stop - start) * 2)

        def prefix_fits(end: int, offset: int = start) -> bool:
            return fits(text[offset:end])

        low = _last_fit(low, stop - 1, prefix_fits)
        if low == start:
            raise ValueError("Source metadata and one character must fit a model request.")
        yield text[start:low]
        step, start = low - start, low


def _extend(
    first: SummaryChunk,
    groups: list[SummaryChunk],
    offset: int,
    fits: Callable[[SummaryChunk], bool],
) -> tuple[SummaryChunk, int]:
    """Grow by the size of the accepted prefix, then find the exact last complete record."""

    def merged(end: int) -> SummaryChunk:
        batch = groups[offset:end]
        return SummaryChunk(
            "\n".join([first.text, *(item.text for item in batch)]),
            combine_sources([first.sources, *(item.sources for item in batch)]),
        )

    chunk, start = first, offset
    while start < len(groups):
        stop = start + 1
        added = len(groups[start].text) + 1
        while stop < len(groups) and added + len(groups[stop].text) < len(chunk.text):
            added += len(groups[stop].text) + 1
            stop += 1

        candidate = merged(stop)
        if not fits(candidate):
            end = _last_fit(start, stop - 1, lambda i: fits(merged(i)))
            return (chunk if end == start else merged(end)), end
        chunk, start = candidate, stop
    return chunk, start


def summary_chunks(
    groups: list[SummaryChunk], fits: Callable[[SummaryChunk], bool]
) -> list[SummaryChunk]:
    """Pack intact records when possible, accounting for source IDs and serialized quoting."""
    chunks: list[SummaryChunk] = []
    start = 0
    while start < len(groups):
        group = groups[start]
        start += 1

        def part_fits(text: str, sources: list[ContextSource] = group.sources) -> bool:
            return fits(SummaryChunk(text, sources))

        if group.text:
            for part in _fitting_parts(group.text, part_fits):
                chunks.append(SummaryChunk(part, group.sources))
            chunks[-1], start = _extend(chunks[-1], groups, start, fits)
    return chunks


def token_fragments(text: str, max_tokens: int) -> Iterator[str]:
    """Split only when the real local input estimate requires another request."""
    if max_tokens <= estimate_input([[HumanMessage(content="")]], {}).total:
        raise ValueError("The summary input cannot accommodate its message envelope.")
    yield from _fitting_parts(
        text, lambda part: estimate_input([[HumanMessage(content=part)]], {}).total <= max_tokens
    )


async def pack_summary_fragments(
    fragments: AsyncIterator[str],
    max_tokens: int,
) -> AsyncIterator[str]:
    pending = ""
    async for text in fragments:
        for part in token_fragments(text, max_tokens):
            combined = pending + ("\n" if pending else "") + part
            if (
                pending
                and estimate_input([[HumanMessage(content=combined)]], {}).total > max_tokens
            ):
                yield pending
                pending = part
            else:
                pending = combined
    if pending:
        yield pending
