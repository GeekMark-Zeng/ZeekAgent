"""Carry an affirmed workspace into a replan only for its original local responsibility."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field, replace

from sqlalchemy import func, literal, or_, select, true, union_all
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, FromClause

from zeekagent.domain.hyper_planning import HyperPlan, HyperSourceAssignment
from zeekagent.domain.hyper_source_text import (
    addressed_ranges,
    native_execution_reference,
    prose_sentences,
    requests_independent_task,
    source_passages,
)
from zeekagent.domain.hyper_target_exclusions import workspace_exclusions
from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.domain.workspace_profile import label_key
from zeekagent.modules.contracts.api.target_selection import TargetSelection
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    sessions,
    workspace_aliases,
    workspace_binding_revision,
    workspaces,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.execution_activity import (
    with_execution,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.plan_membership import (
    assignment_in_plan,
    execution_source,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.private_passages import (
    PrivateDelivery,
    original_deliveries,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    active_source_mandate,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    mandates,
    objectives,
    plan_edges,
    source_spans,
    target_resolutions,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.target_directory import (
    workspace_summaries,
)
from zeekagent.modules.storage.internal.persistence.run_tables import runs

# An instruction naming a new destination goes through the current-input selector.
_NEW_SCOPE = re.compile(
    r"\b(?:instead|only|elsewhere|reassign|transfer|redirect|switch|move|different|another|"
    r"delegate|send|forward|share|assign)\b|\b(?:session|hitem)_[a-z0-9]+|"
    r"\u6539\u6d3e|\u6539\u4e3a|\u8f6c\u4ea4|\u6539\u7528|\u6362\u5230|\u53ea\u5728|\u4ec5\u9650|\u53d1\u7ed9",
    re.IGNORECASE,
)
_EXPLICIT_WORKSPACE = re.compile(
    r"\bworkspace_[a-z0-9]+|[a-z]:[\\/]|(?<![\w/:])/(?![\s/])|\\\\", re.I
)


@dataclass(frozen=True)
class NativeBinding:
    assignment: str
    run: str
    generation: int
    status: str
    session: str
    control_epoch: int


@dataclass(frozen=True)
class PriorPlacement:
    item: str
    outcome: str
    workspace: HyperWorkspaceSummary
    requirement: str
    revision: int
    index: int
    native: NativeBinding | None
    source: str
    keep_queued_source: bool = False
    needs_confirmation: bool = False
    private: tuple[PrivateDelivery, ...] = ()


@dataclass
class PreviousScope:
    owner: int | None
    participants: set[int]
    joint: bool
    placements: dict[int, PriorPlacement] = field(default_factory=dict)


def _same_proposal(plan: HyperPlan, index: int, p: PriorPlacement, policy: TargetSelection) -> bool:
    proposal = plan.proposals[index]
    if p.outcome != proposal.outcome:
        return False
    if not (reference := proposal.workspace_reference):
        return True
    stated = policy.exact(reference.strip(), [p.workspace])
    names = {label_key(n) for n in (p.workspace.name, *p.workspace.aliases)}
    return label_key(reference) in names or bool(stated and stated[1] in ("id", "path"))


def _exact_passages(
    text: str, claims: list[HyperSourceAssignment]
) -> list[tuple[int, int, HyperSourceAssignment]]:
    try:
        located = source_passages(text, claims)
    except ValueError:
        # A reporting-only passage may have been masked in the planning input.
        return []
    return [
        (start, end, claim)
        for start, end, claim in located
        if claim is not None and text[start:end] == claim.quote
    ]


async def _confirmed_spans(
    conn: AsyncConnection,
    source: RowMapping,
    historical: dict[int, list[HyperSourceAssignment]],
    plan: HyperPlan,
    policy: TargetSelection,
) -> dict[tuple[int, int, int], PriorPlacement]:
    goal, revision = source["objective_id"], source["input_revision"]
    u, s, t, w, ws, a = (
        inputs.c,
        source_spans.c,
        target_resolutions.c,
        work_items.c,
        workspaces.c,
        assignments.c,
    )
    authorized = (
        select(u.id)
        .select_from(inputs.join(mandates, active_source_mandate))
        .where(
            u.objective_id == goal,
            u.issuer_kind == "user",
            u.work_item_id.is_(None),
            u.request_epoch == source["request_epoch"],
            u.input_revision >= restore_input_floor(goal),
        )
        .correlate(None)
    )
    originals = await conn.execute(
        select(u.id, u.input_revision, u.text).where(
            u.id.in_(authorized),
            u.input_revision.in_({revision, *historical}),
        )
    )
    texts = {row.input_revision: (row.id, row.text) for row in originals}
    if revision not in texts or texts[revision][0] != source["id"]:
        return {}
    prior = (
        select(func.max(t.input_revision))
        .where(t.objective_id == goal, t.input_revision < revision)
        .correlate(None)
        .scalar_subquery()
    )
    valid_execution = (
        (a.status == "active")
        & assignment_in_plan(w.input_revision)
        & (a.settings_revision <= w.settings_revision)
        & sessions.c.archived_at.is_(None)
        & select(mandates.c.id)
        .where(
            mandates.c.id == runs.c.snapshot_json["execution_limit"]["mandate_id"].as_string(),
            mandates.c.objective_id == w.objective_id,
            mandates.c.version == a.mandate_revision,
            mandates.c.status == "active",
        )
        .correlate(runs, work_items, assignments)
        .exists()
    )
    joint = any(len(c.participant_indices) > 1 for claims in historical.values() for c in claims)
    membership: FromClause = source_spans
    member_index: ColumnElement[int] = s.owner_index
    if joint:
        peers = func.json_each(s.participant_indices).table_valued("value")
        membership = source_spans.join(peers, true())
        member_index = peers.c.value
    rows = await conn.execute(
        select(
            s.source_revision,
            s.start_offset,
            s.end_offset,
            s.owner_index,
            s.participant_indices,
            s.joint_required,
            t.outcome,
            t.workspace,
            w.id,
            w.goal_ref,
            w.input_revision,
            t.proposal_index,
            execution_source(target_resolutions).label("execution_source"),
            a.id.label("assignment"),
            runs.c.id.label("run"),
            runs.c.generation,
            runs.c.status,
            w.session_id,
            w.control_epoch,
            (
                (w.management_state == "managed")
                & (w.intent == "active")
                & or_(w.session_id.is_(None), valid_execution)
            ).label("can_retain"),
        )
        .select_from(
            with_execution(
                membership.join(
                    target_resolutions,
                    (t.objective_id == s.objective_id)
                    & (t.input_revision == s.plan_revision)
                    & (t.proposal_index == member_index),
                )
                .join(work_items, w.id == t.work_item_id)
                .join(workspaces, ws.id == w.workspace_id)
                .join(objectives, objectives.c.id == w.objective_id)
            )
        )
        .where(
            s.objective_id == goal,
            s.plan_revision == prior,
            s.source_input_id.in_([v[0] for v in texts.values()]),
            t.state == "registered",
            t.basis.in_(("id", "path", "alias", "user_choice", "binding")),
            t.source_input_id.in_(authorized),
            w.objective_id == goal,
            w.input_revision == prior,
            ws.archived_at.is_(None),
            ws.deleted_at.is_(None),
            t.workspace["id"].as_string() == ws.id,
            func.coalesce(t.workspace["location_epoch"].as_integer(), 1) == ws.location_epoch,
            func.coalesce(
                t.workspace["binding_revision"].as_integer(), t.workspace["version"].as_integer()
            )
            == workspace_binding_revision(),
        )
    )
    indexed: dict[tuple[int, int, int], PreviousScope] = {}
    for row in rows:
        key = row.source_revision, row.start_offset, row.end_offset
        scope = indexed.setdefault(
            key, PreviousScope(row.owner_index, set(row.participant_indices), row.joint_required)
        )
        scope.placements[row.proposal_index] = PriorPlacement(
            row.id,
            row.outcome,
            HyperWorkspaceSummary.model_validate(row.workspace),
            row.goal_ref,
            row.input_revision,
            row.proposal_index,
            NativeBinding(
                row.assignment,
                row.run,
                row.generation,
                row.status,
                row.session_id,
                row.control_epoch,
            )
            if row.assignment and row.can_retain
            else None,
            row.execution_source,
            needs_confirmation=not row.can_retain,
        )
    located = []
    anchors: dict[int, set[str]] = defaultdict(set)
    confirmed: dict[tuple[int, int, int], PriorPlacement] = {}
    for number, claims in historical.items():
        if number not in texts:
            continue
        for start, end, claim in _exact_passages(texts[number][1], claims):
            previous = indexed.get((number, start, end))
            if not previous or previous.participants != previous.placements.keys():
                continue
            members = claim.participant_indices
            if not previous.joint and len(members) == 1 and claim.owner_index == members[0]:
                if previous.owner in previous.placements and len(previous.participants) == 1:
                    match = previous.placements[previous.owner]
                    confirmed[number, members[0], start] = match
                    anchors[members[0]].add(match.item)
            elif previous.joint and len(members) > 1 and len(members) == len(previous.participants):
                located.append((number, start, claim, previous))
    for number, start, claim, previous in located:
        assigned = {}
        for index in claim.participant_indices:
            candidates = [
                p
                for old, p in previous.placements.items()
                if (old == previous.owner) == (index == claim.owner_index)
                and (not anchors[index] or anchors[index] == {p.item})
                and _same_proposal(plan, index, p, policy)
            ]
            if len(candidates) == 1:
                assigned[index] = candidates[0]
        if len({p.index for p in assigned.values()}) == len(previous.participants):
            confirmed.update({(number, i, start): p for i, p in assigned.items()})
    return confirmed


async def _mentioned_labels(
    conn: AsyncConnection,
    text: str,
    cutoff: int,
) -> tuple[dict[str, set[str]], dict[str, set[str]]]:
    """Read only directory labels present in this input, including any competing owner."""
    w, a = workspaces.c, workspace_aliases.c
    message = literal(label_key(text))
    live = (w.archived_at.is_(None), w.deleted_at.is_(None))
    rows = await conn.execute(
        union_all(
            select(w.display_name_key, w.id, literal(True)).where(
                *live, func.instr(message, w.display_name_key) > 0
            ),
            select(a.alias_key, w.id, a.id <= cutoff)
            .select_from(workspace_aliases.join(workspaces, w.id == a.workspace_id))
            .where(*live, func.instr(message, a.alias_key) > 0),
        )
    )
    owners: dict[str, set[str]] = defaultdict(set)
    eligible: dict[str, set[str]] = defaultdict(set)
    for label, workspace, existed in rows:
        if label:
            owners[label].add(workspace)
            if existed:
                eligible[label].add(workspace)
    return owners, eligible


async def _native_scope_changes(
    conn: AsyncConnection,
    goal: str,
    plan: HyperPlan,
    chosen: dict[int, PriorPlacement],
    matches: Counter[int],
) -> set[int]:
    """A native task keeps its scope only when all prior duties and incoming edges still agree."""
    native = chosen
    if not native:
        return set()
    prior = next(iter(native.values())).revision
    s, e = source_spans.c, plan_edges.c
    affected = {p.index for p in native.values()}
    before: Counter[int] = Counter()
    for participants in await conn.scalars(
        select(s.participant_indices).where(s.objective_id == goal, s.plan_revision == prior)
    ):
        before.update(i for i in participants if i in affected)
    previous_edges: dict[int, set[tuple[int, str]]] = defaultdict(set)
    for upstream, downstream, result in await conn.execute(
        select(e.upstream_index, e.downstream_index, e.required_result).where(
            e.objective_id == goal, e.input_revision == prior, e.downstream_index.in_(affected)
        )
    ):
        previous_edges[downstream].add((upstream, result))
    now_edges: dict[int, set[tuple[int, str]]] = defaultdict(set)
    for edge in plan.dependencies or []:
        if edge.downstream_index in native:
            upstream = chosen.get(edge.upstream_index)
            now_edges[edge.downstream_index].add(
                (upstream.index if upstream else -1, edge.required_result.strip())
            )
    return {
        i
        for i, p in native.items()
        if before[p.index] != matches[i] + sum(len(receipt.ranges) for receipt in p.private)
        or previous_edges[p.index] != now_edges[i]
    }


def _same_recipient(
    clause: str,
    prior: HyperWorkspaceSummary,
    live: HyperWorkspaceSummary,
    owners: dict[str, set[str]],
    eligible: dict[str, set[str]],
    policy: TargetSelection,
) -> bool:
    if requests_independent_task(clause):
        return False
    names = {name for name in owners if policy.mentioned(name, clause, identity=True, alias=True)}
    stable = {label_key(n) for n in (prior.name, *prior.aliases)}
    identity = any(
        policy.mentioned(ref, clause, identity=True) for ref in (live.id, live.root_path)
    )
    for _, _, reference in addressed_ranges(clause):
        exact = policy.exact(reference, [live])
        if (not exact or exact[1] not in ("id", "path")) and label_key(
            reference
        ) not in names & stable:
            return False
    markers = _EXPLICIT_WORKSPACE.findall(clause)
    if markers:
        # The user may repeat a known path instead of a unique display name. A second
        # destination in the same clause still needs a selection.
        return identity and len(markers) == 1 and all(live.id in owners[n] for n in names)
    return {ws for n in names for ws in owners[n]} == {live.id} and any(
        live.id in eligible[n] for n in names & stable
    )


async def previous_workspaces(
    conn: AsyncConnection, source: RowMapping, plan: HyperPlan, policy: TargetSelection
) -> dict[int, PriorPlacement]:
    revision, message = source["input_revision"], source["text"]
    if (
        revision == 1
        or not plan.source_assignments
        or _NEW_SCOPE.search(message)
        or workspace_exclusions(message)
        or any(
            native_execution_reference(ref) or ref.startswith("hitem_")
            for _, _, ref in addressed_ranges(message)
        )
    ):
        return {}
    historical: dict[int, list[HyperSourceAssignment]] = defaultdict(list)
    fresh: dict[int, list[str]] = defaultdict(list)
    invalid: set[int] = set()
    for claim in plan.source_assignments:
        if claim.input_revision < revision:
            historical[claim.input_revision].append(claim)
        elif claim.input_revision == revision:
            if claim.owner_index is None or claim.participant_indices != [claim.owner_index]:
                invalid.update(claim.participant_indices)
            else:
                fresh[claim.owner_index].append(claim.quote)
    if not historical:
        return {}
    matches = await _confirmed_spans(conn, source, historical, plan, policy)
    chosen: dict[int, PriorPlacement] = {}
    counts: Counter[int] = Counter()
    for (_, index, _), match in matches.items():
        if index in chosen and chosen[index].item != match.item:
            invalid.add(index)
        if not _same_proposal(plan, index, match, policy):
            invalid.add(index)
        chosen[index] = match
        counts[index] += 1
    totals = Counter(
        i for claims in historical.values() for c in claims for i in c.participant_indices
    )
    uses = Counter(match.item for match in chosen.values())
    chosen = {
        i: p
        for i, p in chosen.items()
        if i not in invalid and counts[i] == totals[i] and uses[p.item] == 1
    }
    if not chosen:
        return {}
    current = await conn.execute(
        workspace_summaries().where(workspaces.c.id.in_({p.workspace.id for p in chosen.values()}))
    )
    live = {row.id: HyperWorkspaceSummary.model_validate(row) for row in current.mappings()}
    sentences = set()
    for left, punctuation, end in prose_sentences(message):
        for right in (punctuation, end):
            part = message[left:right]
            sentences.add((left + len(part) - len(part.lstrip()), left + len(part.rstrip())))
    fresh_claims = [claim for claim in plan.source_assignments if claim.input_revision == revision]
    # An unassigned destination must not be mistaken for an unrelated addition.
    try:
        unallocated_identity = any(
            not claim and _EXPLICIT_WORKSPACE.search(message[left:right])
            for left, right, claim in source_passages(message, fresh_claims)
        )
    except ValueError:
        unallocated_identity = True
    complete = Counter(
        claim.owner_index
        for start, end, claim in _exact_passages(message, fresh_claims)
        if (start, end) in sentences
    )
    owners, eligible = (
        await _mentioned_labels(conn, message, source["alias_cutoff"])
        if fresh.keys() & chosen.keys()
        else ({}, {})
    )
    verified: dict[int, PriorPlacement] = {}
    for index, placement in chosen.items():
        workspace = live[placement.workspace.id]
        if (
            not placement.needs_confirmation
            and not unallocated_identity
            and complete[index] == len(fresh[index])
            and all(
                _same_recipient(clause, placement.workspace, workspace, owners, eligible, policy)
                for clause in fresh[index]
            )
        ):
            verified[index] = replace(placement, workspace=workspace)
    private = (
        await original_deliveries(
            conn,
            source["objective_id"],
            next(iter(verified.values())).revision,
            source["request_epoch"],
            {p.item for p in verified.values()},
        )
        if verified
        else {}
    )
    verified = {i: replace(p, private=tuple(private.get(p.item, ()))) for i, p in verified.items()}
    changed = await _native_scope_changes(conn, source["objective_id"], plan, verified, counts)
    has_settings = bool(source["execution_settings"]) or await conn.scalar(
        select(mandates.c.id).where(
            mandates.c.id == "mandate:" + source["id"],
            mandates.c.scope_refs[1]["kind"].as_string() == "receiver_directives",
        )
    )
    return {
        i: replace(
            verified[i],
            keep_queued_source=(
                not verified[i].native and i not in changed and not fresh[i] and not has_settings
            ),
        )
        if i in verified and (i not in changed or (not p.native and p.item not in private))
        else replace(p, needs_confirmation=True)
        for i, p in chosen.items()
    }
