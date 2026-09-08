"""Bound quoted summary inputs while retaining the exact sources of each segment."""

from dataclasses import dataclass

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
