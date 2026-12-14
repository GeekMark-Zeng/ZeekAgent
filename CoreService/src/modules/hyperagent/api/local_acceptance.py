"""Keep generic per-workspace verification bound to the work it actually checks."""

import re

from zeekagent.domain.hyper_independent_checks import (
    IndependentCheck,
    combine_checks,
    generic_local_check,
    require_named_receivers,
)
from zeekagent.domain.hyper_planning import (
    HyperPlanningOutput,
    HyperProposal,
    HyperSourceAssignment,
)
from zeekagent.domain.hyper_reference_data import outcome_passages
from zeekagent.domain.hyper_source_text import (
    addressed_ranges,
    locate_source_quote,
    prose_sentences,
    requests_independent_task,
)
from zeekagent.domain.workspace_profile import label_key
from zeekagent.modules.hyperagent.api.targets import WorkspaceTargetSelection

_EXPLICIT_STAGING = re.compile(
    r"\b(?:agents?|reviewers?|approval|handoffs?|sessions?|tickets?|work orders?|"
    r"separate(?:ly)?|independent(?:ly)?|tasks?|stages?|phases?)\b|"
    r"\u4f1a\u8bdd|\u5de5\u5355|\u5ba1\u6279|\u72ec\u7acb|\u5206\u9636\u6bb5|\u4ea4\u63a5|"
    r"\u5206\u5f00|\u590d\u6838|\u4efb\u52a1|\u667a\u80fd\u4f53",
    re.I,
)


# Only an original order that explicitly sets a single recipient and ticket count
# can override the model's suggested internal stages. No inference from task titles.
_SINGLE_ORDER = re.compile(
    r"^\s*(?:"
    r"(?:\u8bf7)?(?:\u73b0\u5728)?(?:\u7ed9|\u5411)[ \t]*"
    r"(?:\u5df2\u767b\u8bb0\u7684|\u5df2\u6ce8\u518c\u7684)?"
    r"[ \t]*(?P<zh>[\w][\w.-]{0,127})[ \t]*\u5de5\u4f5c\u533a[ \t]*(?:\u6d3e\u53d1|\u4e0b\u53d1)"
    r"[ \t]*(?:\u4e00|1)\u5f20(?:\u72ec\u7acb)?(?:\u5f00\u53d1)?\u5de5\u5355"
    r"|(?:please[ \t]+)?(?:send|assign|dispatch)[ \t]+(?:one|a single)[ \t]+"
    r"(?:independent[ \t]+)?(?:development[ \t]+)?(?:ticket|work order|work item)[ \t]+"
    r"to[ \t]+(?:the[ \t]+)?(?P<en>[\w][\w.-]{0,127})[ \t]+workspace"
    r")[ \t]*[,\uff0c:\uff1a][ \t]*",
    re.I,
)
_OTHER_ORDER = re.compile(
    r"\b(?:assign|dispatch|delegate|workspaces?|tickets?|handoffs?|work orders?|"
    r"separate (?:tasks?|reviews?)|reviewers?)\b|"
    r"\u5de5\u4f5c\u533a|\u5de5\u5355|\u6d3e\u53d1|\u5206\u6d3e|\u59d4\u6d3e|\u4ea4\u63a5|"
    r"\u53e6\u5f00|\u5206\u5f00|\u72ec\u7acb(?:\u590d\u6838|\u9a8c\u6536)|\u4f1a\u8bdd",
    re.I,
)


def bind_single_order(plan: HyperPlanningOutput, original: str) -> HyperPlanningOutput:
    """Reconstruct a complete initial order from its exact source, never its paraphrases."""
    header = _SINGLE_ORDER.match(original)
    claims = plan.source_assignments
    if not header or not claims:
        return plan
    recipient = header["zh"] or header["en"]
    body = original[header.end() :]
    if (
        not body.strip()
        or any(p.workspace_reference != recipient for p in plan.proposals)
        or _OTHER_ORDER.search(body)
        or any(addressed_ranges(body))
        or requests_independent_task(body)
    ):
        return plan
    # Every proposed phase must own only its own passage. Locate all quotations in
    # the single current original, even when the model numbered it incorrectly.
    if {c.owner_index for c in claims} != set(range(len(plan.proposals))) or any(
        c.participant_indices and c.participant_indices != [c.owner_index] for c in claims
    ):
        return plan
    try:
        spans = sorted(locate_source_quote(original, c.quote, c.occurrence) for c in claims)
    except ValueError:
        return plan
    cursor = 0 if not original[: spans[0][0]].strip() else header.end()
    for left, right in spans:
        if left < cursor or original[cursor:left].strip():
            return plan
        cursor = right
    if original[cursor:].strip():
        return plan
    return plan.model_copy(
        update={
            "proposals": [HyperProposal(outcome=original.strip(), workspace_reference=recipient)],
            "dependencies": [],
            "source_assignments": [
                HyperSourceAssignment(
                    input_revision=1, quote=original.strip(), owner_index=0, participant_indices=[0]
                )
            ],
        }
    )


def _local_terminals(plan: HyperPlanningOutput) -> dict[str, int]:
    names = [p.workspace_reference or "" for p in plan.proposals]
    distinct = set(names)
    if (
        "" in distinct
        or len(distinct) < 2
        or len({label_key(n) for n in distinct}) != len(distinct)
    ):
        return {}
    terminals = set(range(len(names)))
    for edge in plan.dependencies:
        if names[edge.upstream_index] != names[edge.downstream_index]:
            return {}
        terminals.discard(edge.upstream_index)
    # The input is acyclic. Each connected workspace must have exactly one final owner.
    result = {names[i]: i for i in sorted(terminals)}
    return result if len(result) == len(terminals) == len(distinct) else {}


def bind_local_checks(plan: HyperPlanningOutput, work: str) -> HyperPlanningOutput:
    claims = plan.source_assignments
    if not claims or len(plan.proposals) < 2:
        return plan
    candidates = []
    for start, _, end in prose_sentences(work):
        quote = work[start:end].strip()
        if generic_local_check(quote) and work.count(quote) == 1:
            left = work.index(quote, start, end)
            candidates.append((left, left + len(quote), quote))
    if not candidates:
        return plan

    terminals = _local_terminals(plan)
    if not terminals:
        return plan
    occupied = [locate_source_quote(work, claim.quote, claim.occurrence) for claim in claims]
    policy = WorkspaceTargetSelection()
    added = []
    for start, end, quote in candidates:
        if any(left < end and start < right for left, right in occupied):
            continue
        owners = [
            HyperSourceAssignment(
                input_revision=1, quote=quote, owner_index=i, participant_indices=[i]
            )
            for i in terminals.values()
        ]
        try:
            require_named_receivers(
                combine_checks(owners),
                claims,
                plan.proposals,
                lambda name, text: policy.mentioned(name, text, identity=True, alias=True),
            )
        except ValueError:
            continue
        added.extend(owners)
    if not added:
        return plan
    complete = [*claims, *added]
    if any(
        claim is None or claim.owner_index is None
        for _, _, claim in outcome_passages(work, complete)
    ):
        # Other uncovered prose may identify a further recipient for "each workspace".
        return plan
    return plan.model_copy(update={"source_assignments": complete})


def group_local_phases(plan: HyperPlanningOutput, work: str) -> HyperPlanningOutput:
    """A workspace with one original deliverable can implement and check it in one assignment."""
    if not plan.dependencies or not plan.source_assignments or requests_independent_task(work):
        return plan
    terminals = _local_terminals(plan)
    if not terminals:
        return plan
    roots = set(range(len(plan.proposals))) - {e.downstream_index for e in plan.dependencies}
    if len(roots) != len(terminals):
        return plan
    starts: dict[str, HyperSourceAssignment] = {}
    check: IndependentCheck | None = None
    for _, _, claim in outcome_passages(work, plan.source_assignments):
        if isinstance(claim, IndependentCheck):
            if (
                check is not None
                or not generic_local_check(claim.quote)
                or set(claim.participant_indices) != set(terminals.values())
            ):
                return plan
            check = claim
        elif (
            claim is None
            or claim.owner_index is None
            or claim.owner_index not in roots
            or claim.participant_indices != [claim.owner_index]
            or _EXPLICIT_STAGING.search(claim.quote)
        ):
            return plan
        else:
            name = plan.proposals[claim.owner_index].workspace_reference
            if not name or name in starts:
                return plan
            starts[name] = claim
    if check is None or starts.keys() != terminals.keys():
        return plan
    policy = WorkspaceTargetSelection()
    require_named_receivers(
        check,
        list(starts.values()),
        plan.proposals,
        lambda name, text: policy.mentioned(name, text, identity=True, alias=True),
    )
    # Only verbatim, assigned user text enters each combined task. No other receiver's
    # output, file grant or model-written intermediate instruction crosses into it.
    proposals = []
    assignments = []
    for index, (workspace, anchor) in enumerate(starts.items()):
        proposals.append(
            HyperProposal(workspace_reference=workspace, outcome=anchor.quote + "\n" + check.quote)
        )
        assignment = {"owner_index": index, "participant_indices": [index]}
        assignments.append(anchor.model_copy(update=assignment))
        assignments.append(
            HyperSourceAssignment(
                input_revision=check.input_revision,
                quote=check.quote,
                occurrence=check.occurrence,
                owner_index=index,
                participant_indices=[index],
            )
        )
    return plan.model_copy(
        update={"proposals": proposals, "dependencies": [], "source_assignments": assignments}
    )
