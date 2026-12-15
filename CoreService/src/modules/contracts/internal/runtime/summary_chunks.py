"""Bound quoted summary inputs while retaining the exact sources of each segment."""

from collections.abc import AsyncIterator, Callable, Iterator
from dataclasses import dataclass

from langchain_core.messages import HumanMessage

from zeekagent.domain.contexts import ContextSource
from zeekagent.modules.contracts.internal.runtime.context_limits import estimate_input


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
        high = stop - 1
        while low < high:
            middle = (low + high + 1) // 2
            if fits(text[start:middle]):
                low = middle
            else:
                high = middle - 1
        if low == start:
            raise ValueError("Source metadata and one character must fit a model request.")
        yield text[start:low]
        step, start = low - start, low


def summary_chunks(
    groups: list[SummaryChunk], fits: Callable[[SummaryChunk], bool]
) -> list[SummaryChunk]:
    """Pack intact records when possible, accounting for source IDs and serialized quoting."""
    chunks: list[SummaryChunk] = []
    pending: SummaryChunk | None = None
    for group in groups:
        if pending:
            merged = SummaryChunk(
                pending.text + "\n" + group.text,
                combine_sources([pending.sources, group.sources]),
            )
            if fits(merged):
                pending = merged
                continue
            chunks.append(pending)
            pending = None

        def part_fits(text: str, sources: list[ContextSource] = group.sources) -> bool:
            return fits(SummaryChunk(text, sources))

        for part in _fitting_parts(group.text, part_fits):
            if pending:
                chunks.append(pending)
            pending = SummaryChunk(part, group.sources)
    if pending:
        chunks.append(pending)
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
