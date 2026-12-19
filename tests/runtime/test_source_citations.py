"""A line citation must be determined by the visible pages of the verified file version."""

import pytest

from zeekagent.adapters.engines.langgraph.verification.source_citations import (
    SourceQuote,
    locate,
    observed_lines,
)
from zeekagent.domain.errors import ServiceError


def test_overlapping_pages_preserve_line_numbers_and_do_not_make_a_quote_ambiguous():
    pages = [
        {"path": "guide.md", "digest": "v2", "start_line": 8, "text": "first\r\n\r\n"},
        {"path": "guide.md", "digest": "v2", "start_line": 9, "text": "\r\nlast\r\n"},
        {"path": "guide.md", "digest": "v1", "start_line": 1, "text": "first\n\nlast\n"},
    ]
    lines = observed_lines(pages, {"guide.md": "v2"})["guide.md"]
    quote = SourceQuote(path="guide.md", quote="first\n\nlast")
    assert locate(quote, lines) == "guide.md:8-10  first\n\nlast"
    with pytest.raises(ServiceError, match="No matching quote"):
        locate(quote, {8: "first", 10: "last"})


def test_repeated_lines_require_a_matching_explicit_location():
    lines = {5: "return value", 17: "return value"}
    quote = SourceQuote(path="core.js", quote="return value")
    with pytest.raises(ServiceError, match="Ambiguous quote"):
        locate(quote, lines)
    with pytest.raises(ServiceError, match="No matching quote"):
        locate(quote.model_copy(update={"start_line": 6}), lines)
    assert locate(quote.model_copy(update={"start_line": 17}), lines) == "core.js:17  return value"
