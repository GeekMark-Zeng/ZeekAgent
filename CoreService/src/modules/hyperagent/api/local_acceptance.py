"""Keep generic per-workspace verification bound to the work it actually checks."""

import re
from itertools import groupby, pairwise

from zeekagent.domain.hyper_independent_checks import (
    IndependentCheck,
    combine_checks,
    generic_local_check,
    require_named_receivers,
)
from zeekagent.domain.hyper_plan_graph import invalid_plan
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


def _single_order_header(plan: HyperPlanningOutput, original: str) -> tuple[str, int] | None:
    header = _SINGLE_ORDER.match(original)
    if not header:
        return None
    recipient = header["zh"] or header["en"]
    body = original[header.end() :]
    if (
        not body.strip()
        or any(p.workspace_reference != recipient for p in plan.proposals)
        or _OTHER_ORDER.search(body)
        or requests_independent_task(body)
    ):
        return None
    return recipient, header.end()


def _local_chain(
    plan: HyperPlanningOutput, claims: list[HyperSourceAssignment], *, fully_quoted: bool
) -> bool:
    """Several adjacent clauses may belong to a single local stage."""
    owners = [claim.owner_index for claim in claims]
    if fully_quoted:
        owners = [owner for owner, _ in groupby(owners)]
    stages = set(range(len(plan.proposals)))
    if len(owners) != len(stages) or set(owners) != stages:
        return False
    if {(e.upstream_index, e.downstream_index) for e in plan.dependencies} != set(pairwise(owners)):
        return False
    seen: set[int] = set()
    for claim in claims:
        if claim.owner_index is None:
            return False
        seen.add(claim.owner_index)
        members = set(claim.participant_indices)
        if members and (
            claim.owner_index not in members
            or len(members) != len(claim.participant_indices)
            # Later local stages may share a fully quoted constraint. Never
            # use these shared claims to infer ownership of a gap in the text.
            or not members <= (stages if fully_quoted else seen)
        ):
            return False
    return True


# Only a plain, standalone cardinality limit can sit between two anchored phases.
# Do not consume quoted examples, paths, compound directives or other sentences.
_CARDINALITY = re.compile(
    r"(?:(?!.*\b(?:then|and|or)\b)(?:at most|only|no more than) (?:one|\d+) (?:[\w-]+ ){1,8}"
    r"(?:can|may|must|shall) [\w-]+[.]|"
    r"[\w ]{1,64}?(?:\u53ea\u80fd|\u81f3\u591a|\u6700\u591a|\u4e0d\u8d85\u8fc7)"
    r"(?!.*(?:\u5e76|\u518d|\u53e6|\u7136\u540e|\u540c\u65f6|\u4e14|\u6216))"
    r"[\u4e00\u4e24\u4e8c\u4e09\u56db\u4e94\u516d\u4e03\u516b\u4e5d\u5341\u767e\u5343\d]{1,12}"
    r"[\w ]{1,24}\u3002)",
    re.I,
)


# A comma can introduce a second instruction just as easily as a deliverable.
# Only recover self-contained documentation and testing nouns between stages.
_SUPPORTING_ITEM = re.compile(
    r"(?:(?:English|Chinese|\u4e2d\u6587|\u82f1\u6587)[ \t]*)?"
    r"(?:README(?:\.md)?|docs?|documentation|\u6587\u6863|\u4f7f\u7528\u8bf4\u660e)|"
    r"(?:(?:repeatable|reproducible|automated|unit|integration)[ \t]+){0,3}tests?(?: suite)?|"
    r"(?:(?:\u53ef\u91cd\u590d|\u53ef\u590d\u73b0)\u7684?)?"
    r"(?:\u81ea\u52a8\u5316)?(?:\u5355\u5143|\u96c6\u6210)?\u6d4b\u8bd5(?:\u7528\u4f8b)?",
    re.I,
)
_ITEM_SEPARATOR = re.compile(r"[,\uff0c\u3001](?:[ \t]+and\b)?|\band\b|[\u548c\u4e0e\u53ca]", re.I)


def _local_continuation(original: str, cursor: int, left: int) -> bool:
    """Restore constraints and enumerations verbatim, never a new command."""
    gap = original[cursor:left].strip()
    if _CARDINALITY.fullmatch(gap):
        return any(
            original[start:end].strip() == gap and not original[cursor:start].strip()
            for start, _, end in prose_sentences(original)
            if cursor <= start < end <= left
        )
    if len(gap) > 256 or not gap.startswith((",", "\uff0c", "\u3001")):
        return False
    items = _ITEM_SEPARATOR.split(gap[1:].removesuffix(".").removesuffix("\u3002"))
    if not all(_SUPPORTING_ITEM.fullmatch(item.strip()) for item in items):
        return False
    return any(
        start < cursor < end <= left and not original[end:left].strip()
        for start, _, end in prose_sentences(original)
    )


def bind_single_order(plan: HyperPlanningOutput, original: str) -> HyperPlanningOutput:
    """Reconstruct a complete initial order from its exact source, never its paraphrases."""
    header = _single_order_header(plan, original)
    claims = plan.source_assignments
    if (
        not header
        or not claims
        or {c.owner_index for c in claims} != set(range(len(plan.proposals)))
    ):
        return plan
    recipient, body_start = header
    # A separately addressed clause prevents rebinding, but it cannot grant more
    # tickets to the initial recipient when all the proposals still name it.
    if any(addressed_ranges(original[body_start:])):
        return plan
    try:
        located = sorted(
            ((*locate_source_quote(original, c.quote, c.occurrence), c) for c in claims),
            key=lambda item: item[:2],
        )
    except ValueError:
        return plan
    first, _, _ = located[0]
    _, last, _ = located[-1]
    fully_quoted = (
        all(claim.input_revision == 1 for claim in claims)
        and not original[:first].strip()
        and not original[last:].strip()
        and all(not original[end:start].strip() for (_, end, _), (start, _, _) in pairwise(located))
    )
    chain = _local_chain(plan, [claim for _, _, claim in located], fully_quoted=fully_quoted)
    cursor = 0 if not original[:first].strip() else body_start
    for left, right, claim in located:
        if (
            not chain
            and claim.participant_indices
            and claim.participant_indices != [claim.owner_index]
        ):
            return plan
        if left < cursor:
            return plan
        if original[cursor:left].strip() and not (
            chain and cursor > body_start and _local_continuation(original, cursor, left)
        ):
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


def require_single_order(plan: HyperPlanningOutput, original: str) -> None:
    """Never publish extra work items when the explicit order could not be safely bound."""
    if len(plan.proposals) > 1 and _single_order_header(plan, original):
        raise invalid_plan("source_acceptance_owner_missing")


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
