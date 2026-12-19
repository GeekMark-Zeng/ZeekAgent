"""Quoted segments preserve exact source membership and all input characters."""

import pytest

from zeekagent.adapters.engines.langgraph.ports.internal.runtime.summary_chunks import (
    SummaryChunk,
    summary_chunks,
)
from zeekagent.domain.contexts import ContextSource


def test_split_and_combine_summary_segments_preserves_exact_source_membership():
    first = ContextSource(id="first", version=1, digest="sha256:" + "a" * 64)
    second = ContextSource(id="second", version=2, digest="sha256:" + "b" * 64)
    chunks = summary_chunks(
        [SummaryChunk("abcdefghijk", [first]), SummaryChunk("xyz", [second])],
        lambda chunk: len(chunk.text) <= 8,
    )
    assert [item.text for item in chunks] == ["abcdefgh", "ijk\nxyz"]
    assert chunks[0].sources == [first]
    assert chunks[1].sources == [first, second]


def test_source_that_cannot_fit_one_character_stops_instead_of_looping():
    source = ContextSource(id="a", version=1, digest="sha256:" + "a" * 64)
    with pytest.raises(ValueError, match="one character"):
        summary_chunks([SummaryChunk("z", [source])], lambda chunk: False)


def test_repeated_splits_do_not_remeasure_the_whole_unread_tail():
    source = ContextSource(id="a", version=1, digest="sha256:" + "a" * 64)
    text = "data " * 10000
    measured = 0

    def fits(part):
        nonlocal measured
        measured += len(part.text)
        return len(part.text) <= 50

    parts = summary_chunks([SummaryChunk(text, [source])], fits)
    assert [part.text for part in parts] == ["data " * 10] * 1000
    assert measured < 20 * len(text)
