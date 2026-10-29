"""Bound quoted summary inputs while retaining the exact sources of each segment."""

from collections.abc import AsyncIterator, Iterator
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


def summary_chunks(groups: list[SummaryChunk], max_chars: int) -> list[SummaryChunk]:
    if max_chars < 1:
        raise ValueError("Summary chunks require a positive character limit.")
    chunks: list[SummaryChunk] = []
    text = ""
    sources: list[ContextSource] = []
    for group in groups:
        for offset in range(0, len(group.text), max_chars):
            part = group.text[offset : offset + max_chars]
            if text and len(text) + len(part) + 1 > max_chars:
                chunks.append(SummaryChunk(text, sources))
                text, sources = "", []
            text += ("\n" if text else "") + part
            sources = combine_sources([sources, group.sources])
    if text:
        chunks.append(SummaryChunk(text, sources))
    return chunks


def token_fragments(text: str, max_tokens: int) -> Iterator[str]:
    """Split only when the real local input estimate requires another request."""
    if max_tokens <= estimate_input([[HumanMessage(content="")]], {}).total:
        raise ValueError("The summary input cannot accommodate its message envelope.")
    while text:
        if estimate_input([[HumanMessage(content=text)]], {}).total <= max_tokens:
            yield text
            return
        low, high = 1, len(text)
        while low < high:
            middle = (low + high + 1) // 2
            if estimate_input([[HumanMessage(content=text[:middle])]], {}).total <= max_tokens:
                low = middle
            else:
                high = middle - 1
        yield text[:low]
        text = text[low:]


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
