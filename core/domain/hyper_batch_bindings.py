"""Bind exact named paragraphs to the acceptance owners chosen by the user."""

import re

from zeekagent.domain.hyper_batch_orders import (
    batch_sections,
    complete_batch_report,
    explicit_batch_order,
    factual_batch_report,
)
from zeekagent.domain.hyper_plan_graph import invalid_plan
from zeekagent.domain.hyper_planning import (
    HyperPlanningOutput,
    HyperProposal,
    HyperSourceAssignment,
)
from zeekagent.domain.hyper_source_text import locate_source_quote

_INDEPENDENT = re.compile(
    r"\bindependent (?:offline )?projects\b"
    r"|\u72ec\u7acb\u5de5\u4f5c\u533a[^\n]*\u53ef\u540c\u65f6\u5f00\u5de5",
    re.I,
)


def _local_assignments(quote: str, header: str, owner: int) -> list[HyperSourceAssignment]:
    return [
        HyperSourceAssignment(
            input_revision=1, quote=source, owner_index=owner, participant_indices=[owner]
        )
        for source in (quote, header)
    ]


def independent_factual_order(original: str, work: str) -> tuple[str, dict[str, str]] | None:
    """Recognize an exhaustive original order with named, independently executable work."""
    header, sections = explicit_batch_order(original), batch_sections(original)
    if not header or not _INDEPENDENT.search(header) or not factual_batch_report(original):
        return None
    tail = complete_batch_report(original)
    if (
        not tail
        or work[slice(*tail)].strip()
        or header not in work
        or any(work.count(section) != 1 for section in sections.values())
    ):
        return None
    if any(
        other in section.casefold()
        for name, section in sections.items()
        for other in sections
        if name != other
    ):
        return None
    return header, sections


def _declared_plan(
    plan: HyperPlanningOutput, header: str, sections: dict[str, str]
) -> HyperPlanningOutput:
    # The issuing paragraph and exact named paragraphs are the complete order. Model-selected
    # aliases and quotations cannot change those owners or turn the last paragraph into work.
    return plan.model_copy(
        update={
            "proposals": [
                HyperProposal(
                    outcome=section,
                    workspace_reference=re.split(r"[:\uff1a]", section, maxsplit=1)[0].strip(),
                )
                for section in sections.values()
            ],
            "dependencies": [],
            "source_assignments": [
                claim
                for index, section in enumerate(sections.values())
                for claim in _local_assignments(section, header, index)
            ],
        }
    )


def bind_batch_sources(plan: HyperPlanningOutput, original: str, work: str) -> HyperPlanningOutput:
    if declared := independent_factual_order(original, work):
        return _declared_plan(plan, *declared)
    header = explicit_batch_order(original)
    if not header:
        return plan
    sections = batch_sections(original)
    if (
        len(sections) < 2
        or header not in work
        or any(work.count(s) != 1 for s in sections.values())
    ):
        return plan
    names = [(p.workspace_reference or "").strip().casefold() for p in plan.proposals]
    named = [name for name in names if name]
    if len(named) != len(sections) or set(named) != set(sections):
        return plan

    extra = names.index("") if len(names) == len(sections) + 1 else None
    tail = complete_batch_report(original) if extra is not None else None
    if extra is not None:
        if (
            not tail
            or work[slice(*tail)].strip()
            or any(
                edge.downstream_index != extra
                or edge.upstream_index not in range(len(names))
                or edge.upstream_index == extra
                for edge in plan.dependencies
            )
        ):
            return plan
    elif len(names) != len(sections) or plan.dependencies:
        return plan

    indexes = {old: new for new, old in enumerate(i for i, name in enumerate(names) if name)}
    owners = {sections[name]: index for index, name in enumerate(names) if name}
    header_start = original.index(header)
    retained = []
    for claim in plan.source_assignments or []:
        try:
            start, end = locate_source_quote(original, claim.quote, claim.occurrence)
        except ValueError as error:
            raise invalid_plan(str(error)) from error
        if claim.input_revision == 1 and tail and tail[0] <= start < end <= tail[1]:
            continue
        if work[start:end] != original[start:end]:
            # Only the reporting projection can decide whether this is a coordinator obligation.
            retained.append(claim)
            continue
        if claim.input_revision == 1 and (
            claim.quote == header
            or (tail and header_start <= start < end <= header_start + len(header))
        ):
            continue
        matches = [
            owner
            for section, owner in owners.items()
            if (left := original.index(section)) <= start < end <= left + len(section)
        ]
        if not matches:
            if extra is not None:
                return plan
            retained.append(claim)
        elif claim.owner_index not in (None, matches[0]) or set(claim.participant_indices) - {
            matches[0]
        }:
            raise invalid_plan("invalid_source_participants")
    # This path is called only for the single original input. Names, location and evidence
    # ownership come from that input; a model's revision number grants no authority.
    for quote, index in owners.items():
        retained.extend(_local_assignments(quote, header, indexes[index]))
    return plan.model_copy(
        update={
            "proposals": [plan.proposals[i] for i in indexes],
            "dependencies": [],
            "source_assignments": retained,
        }
    )
