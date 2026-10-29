"""Quoted segments preserve exact source membership and all input characters."""

from zeekagent.domain.contexts import ContextSource
from zeekagent.modules.contracts.internal.runtime.summary_chunks import SummaryChunk, summary_chunks


def test_split_and_combine_summary_segments_preserves_exact_source_membership():
    first = ContextSource(id="first", version=1, digest="sha256:" + "a" * 64)
    second = ContextSource(id="second", version=2, digest="sha256:" + "b" * 64)
    chunks = summary_chunks(
        [SummaryChunk("abcdefghijk", [first]), SummaryChunk("xyz", [second])], 8
    )
    assert [item.text for item in chunks] == ["abcdefgh", "ijk\nxyz"]
    assert chunks[0].sources == [first]
    assert chunks[1].sources == [first, second]
