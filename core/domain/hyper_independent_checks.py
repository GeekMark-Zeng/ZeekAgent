"""Recognize a single local acceptance instruction repeated for distinct named receivers."""

import re
from collections.abc import Callable, Sequence

from zeekagent.domain.hyper_planning import HyperProposal, HyperSourceAssignment
from zeekagent.domain.workspace_profile import label_key

_DISTRIBUTIVE = re.compile(
    r"\b(?:each (?:workspace|project)|separately|individually|independently)\b"
    r"|\u5206\u522b|\u5404\u81ea",
    re.I,
)
_VERIFY = re.compile(
    r"\b(?:tests?|verify|check|validate)\b|\u6d4b\u8bd5|\u9a8c\u6536|\u6838\u9a8c", re.I
)
_LIMIT = re.compile(
    r"[\r\n;:\uff1b\uff1a]|\b(?:not|except|unless|only|together|joint|combined|shared)\b"
    r"|[\u4e0d\u9664]|\u4ec5|\u53ea|\u5354\u540c|\u534f\u540c|\u5171\u540c|\u8054\u5408|\u8054\u8c03",
    re.I,
)

# Only generic local verification may be inferred from a plan. Paths, quoted data,
# qualifiers and other actions require an explicit assignment of the source passage.
_GENERIC_CHECK = re.compile(
    r"(?:(?:please|run|add|complete|perform|regression|tests?|and|verify|validate|check|acceptance|"
    r"each|workspace|project|separately|individually|independently|the|its|work)\b[\s,]*)+"
    r"|(?:(?:\u8bf7|\u5206\u522b|\u5404\u81ea|\u5de5\u4f5c\u533a|\u9879\u76ee|"
    r"\u8865\u9f50|\u6dfb\u52a0|\u6267\u884c|\u8fdb\u884c|\u5b8c\u6210|\u5b9e\u9645|"
    r"\u56de\u5f52|\u6d4b\u8bd5|\u9a8c\u6536|\u9a8c\u8bc1|\u6838\u9a8c|\u5e76|\u4e14|\u548c)\s*)+",
    re.I,
)


def generic_local_check(quote: str) -> bool:
    return bool(
        re.search(r"\beach (?:workspace|project)\b|\u5206\u522b|\u5404\u81ea", quote, re.I)
        and _VERIFY.search(quote)
        and _GENERIC_CHECK.fullmatch(quote.strip(" \t\r\n,.!\uff0c\u3002\uff01"))
    )


class IndependentCheck(HyperSourceAssignment):
    """A projection of coincident claims; every listed receiver owns the check locally."""


def combine_checks(
    claims: Sequence[HyperSourceAssignment], *, batch_header: bool = False
) -> IndependentCheck:
    quote = claims[0].quote
    owners = [c.owner_index for c in claims if c.owner_index is not None]
    if (
        len(set(owners)) != len(claims)
        or any(c.participant_indices != [c.owner_index] for c in claims)
        or (
            not batch_header
            and (
                not _DISTRIBUTIVE.search(quote) or not _VERIFY.search(quote) or _LIMIT.search(quote)
            )
        )
    ):
        raise ValueError("source_quotes_overlap")
    owners.sort()
    return IndependentCheck(
        input_revision=claims[0].input_revision,
        quote=quote,
        occurrence=claims[0].occurrence,
        owner_index=owners[0],
        participant_indices=owners,
    )


def require_named_receivers(
    check: IndependentCheck,
    claims: Sequence[HyperSourceAssignment],
    proposals: Sequence[HyperProposal],
    mentioned: Callable[[str, str], bool],
) -> None:
    names: set[str] = set()
    anchored = {
        label_key(name)
        for c in claims
        if c.quote != check.quote and c.owner_index is not None and c.owner_index < len(proposals)
        if (name := proposals[c.owner_index].workspace_reference) and mentioned(name, c.quote)
    }
    for index in check.participant_indices:
        name = proposals[index].workspace_reference if index < len(proposals) else None
        if not name or label_key(name) in names or mentioned(name, check.quote):
            raise ValueError("source_quotes_overlap")
        names.add(label_key(name))
    if names != anchored:
        raise ValueError("source_quotes_overlap")
