"""Bind a native acceptance item to the exact original outcome and delivered workspace snapshot."""

from collections import Counter
from collections.abc import Sequence
from functools import cache
from typing import Any, cast

from sqlalchemy import (
    JSON,
    String,
    and_,
    bindparam,
    case,
    false,
    func,
    or_,
    select,
    tuple_,
    type_coerce,
    update,
)
from sqlalchemy import (
    cast as sql_cast,
)
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement, FromClause, Select

from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    messages,
    sessions,
    workspaces,
)
from zeekagent.adapters.storage.internal.persistence.fork_tables import copy_snapshot_cursors
from zeekagent.adapters.storage.internal.persistence.hyperagent.assigned_passages import (
    superseded_assignment,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_activity import (
    with_execution,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_report import (
    execution_report,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import consumptions
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import valid_grants
from zeekagent.adapters.storage.internal.persistence.hyperagent.joint_evidence import accepted_joint
from zeekagent.adapters.storage.internal.persistence.hyperagent.optional_sources import (
    optional_span,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_extensions import (
    extension_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_task_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import unsettled_work
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_grants import (
    active_input_mandate,
    active_source_mandate,
    direct_command,
    private_to_original_recipient,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_inputs import original_texts
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_replacements import (
    replacement_source,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    mandates,
    objectives,
    source_spans,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.task_queue import task_rows
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.acceptance_outcomes import AssignedOutcome
from zeekagent.domain.hyper_inquiries import NON_PLANNING_STATES
from zeekagent.domain.hyper_requirements import HyperRequirementEvidence
from zeekagent.domain.hyper_tasks import HyperTaskDetail
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest
from zeekagent.domain.verification import inspection_key


def owner_matches() -> ColumnElement[bool]:
    s, t = source_spans.c, target_resolutions.c
    return and_(
        s.objective_id == t.objective_id,
        s.plan_revision == t.input_revision,
        s.owner_index == t.proposal_index,
    )


def independent_peer() -> ColumnElement[bool]:
    s, t = source_spans.c, target_resolutions.c
    members = func.json_each(s.participant_indices).table_valued("value")
    return and_(
        s.objective_id == t.objective_id,
        s.plan_revision == t.input_revision,
        ~s.joint_required,
        s.owner_index != t.proposal_index,
        select(members.c.value).where(members.c.value == t.proposal_index).exists(),
    )


def original_private_delivery() -> ColumnElement[bool]:
    """A new plan number alone cannot acknowledge a recipient's private instruction."""
    s, p = source_spans.c, target_resolutions.c
    command = inputs.alias("private_command")
    ticket = transitions.alias("private_delivery_ticket")
    return ~private_to_original_recipient(s.source_input_id, p.source_input_id) | (
        select(command.c.id)
        .select_from(
            command.join(ticket, ticket.c.cause_ref == command.c.id).join(
                mandates, active_input_mandate(command)
            )
        )
        .where(
            command.c.parent_input_id == s.source_input_id,
            command.c.input_revision == s.source_revision,
            command.c.work_item_id == p.work_item_id,
            command.c.objective_id == s.objective_id,
            direct_command(command),
            command.c.delivery_state == "delivered",
            ticket.c.status == "delivered",
            ticket.c.scope_kind == "work_item",
            ticket.c.scope_id == p.work_item_id,
            ticket.c.action == "deliver_input",
            ticket.c.objective_id == s.objective_id,
            ticket.c.database_epoch == command.c.request_epoch,
        )
        .correlate(source_spans, target_resolutions)
        .exists()
    )


def assignment_not_received() -> ColumnElement[bool]:
    """Gate this exact outcome on its native delivery and the authority for that delivery."""
    command = inputs.alias("acceptance_command")
    s, ticket, grant = source_spans.c, transitions.c, mandates.c
    scope = grant.scope_refs[2]
    ranges = func.json_each(scope["ranges"]).table_valued("value")
    matches = (
        select(ranges.c.value)
        .where(
            func.json_extract(ranges.c.value, "$[0]") == s.start_offset,
            func.json_extract(ranges.c.value, "$[1]") == s.end_offset,
        )
        .correlate(source_spans, mandates)
        .exists()
    )
    invalid_delivery = (
        select(ticket.id)
        .where(
            ticket.action == "deliver_input",
            ticket.cause_ref == command.c.id,
            ticket.scope_kind == "work_item",
            ticket.scope_id == command.c.work_item_id,
            ticket.objective_id == command.c.objective_id,
            ticket.input_revision == s.plan_revision,
            or_(
                scope["kind"].as_string().is_distinct_from("acceptance_assignment"),
                matches
                & ~superseded_assignment(scope["review_id"].as_string())
                & (
                    (command.c.delivery_state != "delivered")
                    | (ticket.status != "delivered")
                    | ~active_input_mandate(command)
                ),
            ),
        )
        .correlate(command, mandates, source_spans)
        .exists()
    )
    # Look up the source's commands first, then probe each ticket by its cause and recipient.
    return (
        select(command.c.id)
        .select_from(command.outerjoin(mandates, grant.id == "mandate:" + command.c.id))
        .where(
            command.c.objective_id == s.objective_id,
            command.c.parent_input_id == s.source_input_id,
            command.c.work_item_id == work_items.c.id,
            command.c.issuer_kind == "coordinator",
            command.c.client_request_id.startswith("acceptance:"),
            invalid_delivery,
        )
        .correlate(source_spans, work_items)
        .exists()
    )


type EvidenceKey = str | tuple[str, str]
type EvidenceProof = tuple[str, str, list[str], str | None]


def verified_items(run: Run, snapshot_id: str) -> dict[EvidenceKey, EvidenceProof]:
    phase = next(
        (p for p in reversed(run.phases) if p.generation == run.generation and p.phase == "verify"),
        None,
    )
    if not phase or phase.status != "completed":
        return {}
    snapshot = phase.details.get("snapshot")
    reports = phase.details.get("reports")
    if (
        not isinstance(snapshot, dict)
        or snapshot.get("snapshot_id") != snapshot_id
        or not isinstance(reports, dict)
    ):
        return {}
    digest = snapshot.get("digest")
    if not isinstance(digest, str) or not digest:
        return {}
    qualified: dict[EvidenceKey, EvidenceProof] = {}
    rejected: set[str] = set()
    for name, entry in reports.items():
        if not isinstance(entry, dict) or entry.get("required") is not True or entry.get("stale"):
            continue
        report = entry.get("report")
        if (
            entry.get("configuration_digest") != run.config_digest
            or entry.get("snapshot") != snapshot
            or not isinstance(report, dict)
            or report.get("status") != "passed"
        ):
            continue
        receipts, items = entry.get("receipts"), report.get("acceptance_items")
        if not isinstance(receipts, list) or not isinstance(items, list):
            continue
        summary = report.get("summary")
        summary_digest = content_digest(summary) if isinstance(summary, str) and summary else None
        inspections = entry.get("inspections", {})
        recorded = {
            identifier
            for receipt in receipts
            if isinstance(receipt, dict)
            and isinstance(identifier := receipt.get("process_id"), str)
            and receipt.get("status") == "exited"
            and receipt.get("termination_reason") == "completed"
            and receipt.get("exit_code") == 0
        }
        for item in items:
            if not isinstance(item, dict) or not isinstance(text := item.get("requirement"), str):
                continue
            identifiers = item.get("process_ids", [])
            if item.get("status") != "passed":
                rejected.add(text)
                continue
            if (
                not isinstance(identifiers, list)
                or not all(isinstance(i, str) and i in recorded for i in identifiers)
                or not identifiers
                and (
                    item.get("evidence_kind") != "inspection"
                    or not isinstance(observation := item.get("evidence"), str)
                    or not isinstance(inspections, dict)
                    or not isinstance(
                        paths := inspections.get(inspection_key(text, observation)), list
                    )
                    or not paths
                    or not all(isinstance(path, str) and path for path in paths)
                )
            ):
                continue
            proof = (name, digest, cast(list[str], identifiers), summary_digest)
            qualified[text] = proof
            if isinstance(reference := item.get("criterion_id"), str):
                qualified[(text, reference)] = proof
    return {
        key: proof
        for key, proof in qualified.items()
        if (key if isinstance(key, str) else key[0]) not in rejected
    }


def source_claims(item_id: str, session_id: str, *, plan_scope: ColumnElement[bool]) -> Select[Any]:
    targets, spans = target_resolutions.c, source_spans.c
    received = inputs.alias("received_followup")
    return (
        select(
            spans.objective_id,
            spans.source_input_id,
            spans.source_revision,
            spans.start_offset,
            spans.end_offset,
            spans.plan_revision,
            spans.joint_required,
            spans.participant_indices,
            spans.evidence,
            spans.owner_index,
            targets.proposal_index,
        )
        .select_from(
            work_items.join(objectives, objectives.c.id == work_items.c.objective_id)
            .join(
                target_resolutions,
                and_(
                    targets.objective_id == objectives.c.id,
                    targets.input_revision == work_items.c.input_revision,
                    targets.work_item_id == work_items.c.id,
                ),
            )
            .join(source_spans, or_(owner_matches(), independent_peer()))
        )
        .where(
            work_items.c.id == item_id,
            work_items.c.session_id == session_id,
            plan_scope,
            work_items.c.intent == "active",
            work_items.c.management_state == "managed",
            objectives.c.intent == "active",
            ~assignment_not_received(),
            original_private_delivery(),
            or_(
                spans.source_revision <= spans.plan_revision,
                select(received.c.id)
                .where(
                    received.c.parent_input_id == spans.source_input_id,
                    received.c.objective_id == spans.objective_id,
                    received.c.work_item_id == item_id,
                    received.c.delivery_state == "delivered",
                )
                .exists(),
            ),
        )
    )


async def publish_evidence(tx: Transaction, run: Run) -> bool:
    limit = run.execution_limit
    if not limit or run.status != "succeeded":
        return False
    claimed = (
        await tx.connection.execute(
            source_claims(limit.work_item_id, run.session_id, plan_scope=current_task_plan())
        )
    ).all()
    if not claimed:
        return False
    row = (
        (
            await tx.connection.execute(
                task_rows(details=True).where(
                    work_items.c.id == limit.work_item_id,
                    runs.c.id == run.id,
                    runs.c.generation == run.generation,
                    ~unsettled_work,
                )
            )
        )
        .mappings()
        .one_or_none()
    )
    if row is None:
        return False
    task = HyperTaskDetail.model_validate(row)
    report = await execution_report(tx.connection, task)
    if (
        not report
        or not report.verification_snapshot_id
        or not report.delivery
        or report.delivery.user_ended is not False
        or report.delivery.verification_status != "completed"
        or not report.checks
        or any(c.status != "passed" for c in report.checks if c.required)
    ):
        return False
    matches = verified_items(run, report.verification_snapshot_id)
    if not matches:
        return False
    originals = await original_texts(
        tx.connection, claimed[0].objective_id, {claim.source_input_id for claim in claimed}
    )
    passages = [originals[r.source_input_id][r.start_offset : r.end_offset] for r in claimed]
    occurrences = Counter(passages)
    updates = []
    for row, text in zip(claimed, passages, strict=True):
        source = AssignedOutcome(row.source_input_id, row.start_offset, row.end_offset, text)
        local = source.for_participant(
            originals[row.source_input_id],
            task.id,
            1 if row.joint_required else len(row.participant_indices),
        )
        matched = matches.get((local.label, local.criterion_id))
        if matched is None and local != source:
            # A complete receipt for the original wording predates per-participant contracts.
            matched = matches.get((source.label, source.criterion_id))
        if matched is None and occurrences[text] == 1:
            matched = matches.get(text)
        if matched is None:
            continue
        check, digest, processes, summary_digest = matched
        joint = None
        if row.joint_required:
            joint = await accepted_joint(
                tx.connection,
                row.objective_id,
                row.plan_revision,
                row.participant_indices,
                task.id,
                run.id,
                run.generation,
                text,
                processes,
            )
            if joint is None:
                continue
        evidence = HyperRequirementEvidence(
            joint=joint,
            task_id=task.id,
            run_id=run.id,
            generation=run.generation,
            check=check,
            summary_digest=summary_digest,
            snapshot_id=report.verification_snapshot_id,
            snapshot_digest=digest,
            message_id=report.delivery.message_id,
            message_version=report.delivery.message_version,
            message_digest=report.delivery.message_digest,
            process_ids=processes,
        )
        proof = evidence.model_dump(mode="json")
        previous = row.evidence or {}
        peers = previous.get("independent", {})
        peer_key = str(row.proposal_index)
        is_peer = row.owner_index != row.proposal_index
        current = (
            peers.get(peer_key)
            if is_peer
            else {k: v for k, v in previous.items() if k != "independent"}
        )
        if current == proof or current == {k: v for k, v in proof.items() if k != "summary_digest"}:
            # An older receipt attested to the check and versions but not to the report prose.
            continue
        if is_peer:
            proof = {**previous, "independent": {**peers, peer_key: proof}}
        elif peers:
            proof["independent"] = peers
        updates.append(
            dict(
                source=row.source_input_id,
                offset=row.start_offset,
                proof=proof,
            )
        )
    if updates:
        spans = source_spans.c
        await tx.connection.execute(
            update(source_spans)
            .where(
                spans.source_input_id == bindparam("source"),
                spans.start_offset == bindparam("offset"),
            )
            .values(evidence=bindparam("proof")),
            updates,
        )
    return bool(updates)


@cache
def live_evidence_query(check_joint: bool, *, peer: bool = False) -> Select[tuple[Any, ...]]:
    """Cache the query structure. Every read evaluates its authority in the caller's snapshot."""
    spans, t, cursor = source_spans.c, target_resolutions.c, copy_snapshot_cursors.c
    proof = (
        type_coerce(
            func.json_extract(
                spans.evidence, '$.independent."' + sql_cast(t.proposal_index, String) + '"'
            ),
            JSON,
        )
        if peer
        else spans.evidence
    )
    joint = proof["joint"]["source"]
    current_joint = (
        select(valid_grants.c.id)
        .select_from(
            valid_grants.join(consumptions, consumptions.c.handoff_id == valid_grants.c.id)
        )
        .where(
            valid_grants.c.id == joint["handoff_id"].as_string(),
            proof["joint"]["check"]["resource_confirmed"].as_boolean().is_(True),
            valid_grants.c.recipient_item_id == proof["task_id"].as_string(),
            valid_grants.c.producer_item_id == joint["producer_task_id"].as_string(),
            valid_grants.c.publication_id == joint["publication_id"].as_string(),
            valid_grants.c.publication_version == joint["publication_version"].as_integer(),
            valid_grants.c.digest == joint["digest"].as_string(),
            consumptions.c.id == joint["receipt_id"].as_string(),
            consumptions.c.run_id == proof["run_id"].as_string(),
            consumptions.c.generation == proof["generation"].as_integer(),
        )
        .correlate(source_spans)
        .exists()
    )
    owned = (
        source_spans.join(target_resolutions, independent_peer() if peer else owner_matches())
        .join(work_items, work_items.c.id == t.work_item_id)
        .join(objectives, objectives.c.id == work_items.c.objective_id)
        .join(workspaces, workspaces.c.id == work_items.c.workspace_id)
    )
    lost = (
        select(consumptions.c.id)
        .where(
            consumptions.c.run_id == runs.c.id,
            consumptions.c.generation == runs.c.generation,
            ~select(valid_grants.c.id)
            .where(valid_grants.c.id == consumptions.c.handoff_id)
            .exists(),
        )
        .correlate(runs)
        .exists()
    )
    command = inputs.alias("accepted_work_item_input")
    receipt = transitions.alias("accepted_instruction_receipt")
    withdrawn_input = (
        select(receipt.c.id)
        .select_from(
            receipt.join(command, command.c.id == receipt.c.cause_ref)
            .join(inputs, inputs.c.id == command.c.parent_input_id)
            .outerjoin(mandates, active_input_mandate(command))
        )
        .where(
            receipt.c.scope_kind == "work_item",
            receipt.c.scope_id == work_items.c.id,
            receipt.c.action == "deliver_input",
            receipt.c.status == "delivered",
            receipt.c.objective_id == work_items.c.objective_id,
            command.c.work_item_id == receipt.c.scope_id,
            command.c.objective_id == receipt.c.objective_id,
            command.c.objective_id == inputs.c.objective_id,
            command.c.issuer_kind == "coordinator",
            command.c.delivery_state == "delivered",
            inputs.c.issuer_kind == "user",
            inputs.c.input_revision >= restore_input_floor(work_items.c.objective_id),
            or_(~objectives.c.review_required, inputs.c.id == spans.source_input_id),
            mandates.c.id.is_(None),
        )
        .correlate(work_items, objectives, source_spans)
        .exists()
    )
    withdrawn = (
        select(inputs.c.id)
        .where(
            inputs.c.objective_id == bindparam("source_objective"),
            inputs.c.issuer_kind == "user",
            inputs.c.input_revision >= restore_input_floor(work_items.c.objective_id),
            or_(~objectives.c.review_required, inputs.c.id == spans.source_input_id),
            or_(
                (inputs.c.delivery_state.not_in(("addressed", *NON_PLANNING_STATES)))
                & (inputs.c.input_revision <= spans.plan_revision)
                & ~select(mandates.c.id).where(active_source_mandate).correlate(inputs).exists(),
                (inputs.c.delivery_state == "addressed")
                & (inputs.c.id == t.source_input_id)
                & (
                    extension_plan(inputs).is_distinct_from(spans.plan_revision)
                    | ~select(mandates.c.id).where(active_source_mandate).correlate(inputs).exists()
                ),
            ),
        )
        .correlate(work_items, objectives, source_spans, target_resolutions)
        .exists()
    )
    query = (
        select(spans.source_input_id, spans.start_offset)
        .select_from(
            with_execution(owned)
            .join(copy_snapshot_cursors, cursor.working_copy_id == sessions.c.working_copy_id)
            .join(messages, messages.c.id == proof["message_id"].as_string())
            .join(
                mandates,
                mandates.c.id == runs.c.snapshot_json["execution_limit"]["mandate_id"].as_string(),
            )
        )
        .where(
            spans.objective_id == bindparam("source_objective"),
            objectives.c.intent == "active",
            current_task_plan(),
            work_items.c.intent == "active",
            work_items.c.management_state == "managed",
            spans.plan_revision == work_items.c.input_revision,
            work_items.c.id == proof["task_id"].as_string(),
            workspaces.c.archived_at.is_(None),
            sessions.c.archived_at.is_(None),
            runs.c.id == proof["run_id"].as_string(),
            runs.c.generation == proof["generation"].as_integer(),
            runs.c.status == "succeeded",
            cursor.snapshot_id == proof["snapshot_id"].as_string(),
            cursor.snapshot_epoch == cursor.effect_epoch,
            messages.c.version == proof["message_version"].as_integer(),
            messages.c.content_digest == proof["message_digest"].as_string(),
            messages.c.status == "completed",
            mandates.c.status == "active",
            mandates.c.version
            == runs.c.snapshot_json["execution_limit"]["mandate_revision"].as_integer(),
            ~unsettled_work,
            ~lost,
            ~withdrawn_input,
            ~withdrawn,
            ~assignment_not_received(),
            original_private_delivery(),
            or_(~spans.joint_required, current_joint) if check_joint else ~spans.joint_required,
        )
    )
    if peer:
        primary = work_items.alias("independent_check_primary")
        return query.where(
            work_items.c.workspace_id
            != select(primary.c.workspace_id)
            .where(primary.c.id == spans.evidence["task_id"].as_string())
            .scalar_subquery()
        )
    # Each peer must independently pass the same receipt, snapshot and authority checks.
    peers = (
        live_evidence_query(False, peer=True)
        .group_by(spans.source_input_id, spans.start_offset)
        .having(
            func.count(work_items.c.workspace_id.distinct())
            == func.json_array_length(spans.participant_indices) - 1
        )
    )
    return query.where(
        spans.joint_required
        | (func.json_array_length(spans.participant_indices) <= 1)
        | tuple_(spans.source_input_id, spans.start_offset).in_(peers)
    )


@cache
def evidence_page_query(check_joint: bool) -> Select[tuple[Any, ...]]:
    s = source_spans.c
    return live_evidence_query(check_joint).where(
        tuple_(s.source_input_id, s.start_offset).in_(bindparam("span_keys", expanding=True))
    )


def live_source(table: FromClause, check_joint: bool) -> ColumnElement[bool]:
    s, c = source_spans.c, table.c
    return (
        live_evidence_query(check_joint)
        .where(s.source_input_id == c.source_input_id, s.start_offset == c.start_offset)
        .correlate(table)
        .exists()
    )


@cache
def delivery_sources(
    check_joint: bool,
    with_optional: bool = False,
    with_replacements: bool = False,
) -> Select[tuple[Any, ...]]:
    """Return pinned outcomes only after verifying all mandatory sources in this snapshot."""
    goal: ColumnElement[str] = bindparam("source_objective")
    candidate = source_spans.alias("delivery_source")
    c = candidate.c
    floor = restore_input_floor(goal)
    stale = select(c.start_offset).where(
        c.objective_id == goal, c.source_revision >= floor, ~live_source(candidate, check_joint)
    )
    published = source_spans.alias("published_source")
    s = published.c
    optional = optional_span(published) if with_optional else false()
    proof: ColumnElement[Any] = s.evidence
    if with_optional:
        stale = stale.where(~optional_span(candidate))
        proof = type_coerce(
            case(
                (~optional, s.evidence),
                (s.evidence.is_not(None) & live_source(published, check_joint), s.evidence),
            ),
            JSON,
        )
    if with_replacements:
        stale = stale.where(replacement_source(candidate).is_(None))
    query = (
        select(
            s.source_input_id,
            s.source_revision,
            s.start_offset,
            s.end_offset,
            optional.label("is_optional"),
            proof.label("evidence"),
        )
        .where(s.objective_id == goal, s.source_revision >= floor, ~stale.correlate(None).exists())
        .order_by(s.source_revision, s.start_offset)
    )
    return query.where(replacement_source(published).is_(None)) if with_replacements else query


async def current_evidence(
    connection: AsyncConnection, objective: str, revision: int | None, rows: Sequence[RowMapping]
) -> set[tuple[str, int]]:
    keys = [
        (r.source_input_id, r.start_offset)
        for r in rows
        if r.evidence and (revision is None or r.plan_revision == revision)
    ]
    if not keys:
        return set()
    result = await connection.execute(
        evidence_page_query(check_joint=any(r.evidence and r.evidence.get("joint") for r in rows)),
        {"source_objective": objective, "span_keys": keys},
    )
    return {(source, offset) for source, offset in result}
