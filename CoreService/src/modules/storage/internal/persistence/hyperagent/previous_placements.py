"""Carry an affirmed workspace into a replan only for its original local responsibility."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass

from sqlalchemy import func, literal, or_, select, union_all
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.hyper_planning import HyperPlan, HyperSourceAssignment
from zeekagent.domain.hyper_source_text import addressed_ranges, prose_sentences, source_passages
from zeekagent.domain.hyper_target_exclusions import workspace_exclusions
from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.domain.runs import TERMINAL_STATUSES
from zeekagent.domain.workspace_profile import label_key
from zeekagent.modules.contracts.api.target_selection import TargetSelection
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    sessions,
    workspace_aliases,
    workspace_binding_revision,
    workspaces,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    active_source_mandate,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    mandates,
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
    r"delegate|send|forward|share|assign)\b|\b(?:workspace|session|hitem)_[a-z0-9]+|"
    r"[a-z]:[\\/]|(?<![\w/])/(?![\s/])|\\\\|"
    r"\u6539\u6d3e|\u6539\u4e3a|\u8f6c\u4ea4|\u6539\u7528|\u6362\u5230|\u53ea\u5728|\u4ec5\u9650|\u53d1\u7ed9",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class PriorPlacement:
    item: str
    outcome: str
    workspace: HyperWorkspaceSummary
    started: bool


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
    conn: AsyncConnection, source: RowMapping, historical: dict[int, list[HyperSourceAssignment]]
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
    # A live execution must be addressed through the original task.
    settled = (
        select(a.id)
        .select_from(
            assignments.join(runs, runs.c.id == a.run_id).join(
                sessions, sessions.c.id == runs.c.session_id
            )
        )
        .where(
            a.work_item_id == w.id,
            a.generation == runs.c.generation,
            a.status == "active",
            runs.c.status.in_(TERMINAL_STATUSES),
            ~unsettled_work,
            sessions.c.id == w.session_id,
            sessions.c.workspace_id == ws.id,
            sessions.c.deleted_at.is_(None),
            sessions.c.archived_at.is_(None),
        )
        .correlate(work_items, workspaces)
        .exists()
    )
    rows = await conn.execute(
        select(
            s.source_revision,
            s.start_offset,
            s.end_offset,
            t.outcome,
            t.workspace,
            w.id,
            w.session_id,
        )
        .select_from(
            source_spans.join(
                target_resolutions,
                (t.objective_id == s.objective_id)
                & (t.input_revision == s.plan_revision)
                & (t.proposal_index == s.owner_index),
            )
            .join(work_items, w.id == t.work_item_id)
            .join(workspaces, ws.id == w.workspace_id)
        )
        .where(
            s.objective_id == goal,
            s.plan_revision == prior,
            s.source_input_id.in_([v[0] for v in texts.values()]),
            ~s.joint_required,
            func.json_array_length(s.participant_indices) == 1,
            t.state == "registered",
            t.basis.in_(("id", "path", "alias", "user_choice", "binding")),
            t.source_input_id.in_(authorized),
            w.objective_id == goal,
            w.input_revision == prior,
            w.management_state == "managed",
            w.intent == "active",
            or_(w.session_id.is_(None), settled),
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
    indexed = {
        (row.source_revision, row.start_offset, row.end_offset): PriorPlacement(
            row.id,
            row.outcome,
            HyperWorkspaceSummary.model_validate(row.workspace),
            row.session_id is not None,
        )
        for row in rows
    }
    confirmed = {}
    for number, claims in historical.items():
        if number not in texts:
            continue
        for start, end, claim in _exact_passages(texts[number][1], claims):
            if claim.owner_index is not None and (match := indexed.get((number, start, end))):
                confirmed[number, claim.owner_index, start] = match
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


async def previous_workspaces(
    conn: AsyncConnection, source: RowMapping, plan: HyperPlan, policy: TargetSelection
) -> dict[int, PriorPlacement]:
    revision, message = source["input_revision"], source["text"]
    if (
        revision == 1
        or not plan.source_assignments
        or _NEW_SCOPE.search(message)
        or workspace_exclusions(message)
        or any(addressed_ranges(message))
    ):
        return {}
    historical: dict[int, list[HyperSourceAssignment]] = defaultdict(list)
    fresh: dict[int, list[str]] = defaultdict(list)
    invalid: set[int] = set()
    for claim in plan.source_assignments:
        if claim.owner_index is None or claim.participant_indices != [claim.owner_index]:
            invalid.update(claim.participant_indices)
        elif claim.input_revision < revision:
            historical[claim.input_revision].append(claim)
        elif claim.input_revision == revision:
            fresh[claim.owner_index].append(claim.quote)
    if not historical:
        return {}
    matches = await _confirmed_spans(conn, source, historical)
    chosen: dict[int, PriorPlacement] = {}
    counts: Counter[int] = Counter()
    for (_, index, _), match in matches.items():
        proposal = plan.proposals[index]
        if index in chosen and chosen[index].item != match.item:
            invalid.add(index)
        if match.outcome != proposal.outcome or (match.started and index not in fresh):
            invalid.add(index)
        if ref := proposal.workspace_reference:
            stated = policy.exact(ref.strip(), [match.workspace])
            if not stated or stated[1] not in ("id", "path"):
                invalid.add(index)
        chosen[index] = match
        counts[index] += 1
    totals = Counter(c.owner_index for claims in historical.values() for c in claims)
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
        if complete[index] != len(fresh[index]):
            continue
        workspace = live[placement.workspace.id]
        stable_labels = {
            label_key(n) for n in (placement.workspace.name, *placement.workspace.aliases)
        }
        for clause in fresh[index]:
            labels = {
                name for name in owners if policy.mentioned(name, clause, identity=True, alias=True)
            }
            if {owner for label in labels for owner in owners[label]} != {workspace.id} or not any(
                workspace.id in eligible[label] for label in labels & stable_labels
            ):
                break
        else:
            verified[index] = PriorPlacement(
                placement.item, placement.outcome, workspace, placement.started
            )
    return verified
