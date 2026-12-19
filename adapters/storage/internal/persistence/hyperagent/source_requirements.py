"""Keep original outcomes independent from the coordinator's allocation of work."""

from collections import defaultdict
from typing import TYPE_CHECKING

from sqlalchemy import case, delete, func, insert, literal, or_, select, true, tuple_
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.hyperagent.delivery_reporting import (
    reporting_records,
    work_from_record,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.directory import DirectoryCursor
from zeekagent.adapters.storage.internal.persistence.hyperagent.optional_sources import (
    has_optional,
    optional_span,
    required_targets,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    continued_sources,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_inputs import original_texts
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_replacements import (
    has_replacements,
    replacement_source,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    plan_outcomes,
    requirements,
    source_spans,
    target_resolutions,
)
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_independent_checks import IndependentCheck
from zeekagent.domain.hyper_optional import optional_quote_ranges
from zeekagent.domain.hyper_planning import HyperSourceAssignment
from zeekagent.domain.hyper_reference_data import outcome_passages
from zeekagent.domain.hyper_requirements import (
    HyperRequirement,
    HyperRequirementPage,
    HyperRequirementParticipant,
)

if TYPE_CHECKING:
    from zeekagent.adapters.storage.internal.persistence.hyperagent.previous_placements import (
        PriorPlacement,
    )


async def assign_sources(
    connection: AsyncConnection,
    objective: str,
    plan_revision: int,
    claims: list[HyperSourceAssignment],
    native_passages: list[tuple[int, int, int]] | None = None,
    *,
    retained: dict[int, "PriorPlacement"] | None = None,
) -> None:
    grouped: dict[int, list[HyperSourceAssignment]] = defaultdict(list)
    if native_passages:
        grouped[plan_revision] = []
    for proposed in claims:
        grouped[proposed.input_revision].append(proposed)
    if not grouped:
        return
    messages = (
        await connection.execute(
            select(inputs.c.id, inputs.c.input_revision, inputs.c.text).where(
                inputs.c.objective_id == objective,
                inputs.c.issuer_kind == "user",
                inputs.c.input_revision.in_(grouped),
            )
        )
    ).all()
    old = defaultdict(list)
    for row in await connection.execute(
        select(
            source_spans.c.source_input_id,
            source_spans.c.start_offset,
            source_spans.c.end_offset,
            source_spans.c.joint_required,
            source_spans.c.owner_index,
            source_spans.c.participant_indices,
            source_spans.c.plan_revision,
            source_spans.c.evidence if retained else literal(None).label("evidence"),
            optional_span().label("is_optional"),
        )
        .where(
            source_spans.c.objective_id == objective, source_spans.c.source_revision.in_(grouped)
        )
        .order_by(source_spans.c.source_input_id, source_spans.c.start_offset)
    ):
        old[row.source_input_id].append(row)
    values = []
    reporting = await reporting_records(
        connection, objective, [source for source, _, _ in messages]
    )
    for source, revision, text in messages:
        prior = old[source]
        fixed = (native_passages or []) if revision == plan_revision else []
        named_receivers = {owner for _, _, owner in fixed}
        boundaries = {i for row in prior for i in (row.start_offset, row.end_offset)}
        boundaries.update(bound for start, end, _ in fixed for bound in (start, end))
        if record := reporting.get(source):
            text = work_from_record(text, record)
            boundaries.update(bound for span in record["ranges"] for bound in span)
        index = 0
        native_index = 0
        aliases = optional_quote_ranges(
            text, {(r.start_offset, r.end_offset) for r in prior if r.is_optional}
        )
        protected = [(r.start_offset, r.end_offset) for r in prior]
        protected.extend((start, end) for start, end, _ in fixed)
        for start, end, claim in outcome_passages(
            text, grouped[revision], boundaries, aliases, protected=protected
        ):
            while index < len(prior) and prior[index].end_offset <= start:
                index += 1
            was_joint = (
                index < len(prior)
                and prior[index].start_offset <= start
                and prior[index].joint_required
            )
            participants = claim.participant_indices if claim else []
            owner = claim.owner_index if claim else None
            while native_index < len(fixed) and fixed[native_index][1] <= start:
                native_index += 1
            if (
                native_index < len(fixed)
                and fixed[native_index][0] <= start < fixed[native_index][1]
            ):
                owner = fixed[native_index][2]
                participants = [owner]
            elif named_receivers:
                participants = [index for index in participants if index not in named_receivers]
                if owner in named_receivers:
                    owner = None
            proof = None
            record_revision = plan_revision
            requires_joint = was_joint or (
                len(participants) > 1 and not isinstance(claim, IndependentCheck)
            )
            if index < len(prior) and prior[index].start_offset <= start:
                previous = prior[index]
                if (
                    not previous.joint_required
                    and len(previous.participant_indices) > 1
                    and (
                        not isinstance(claim, IndependentCheck)
                        or len(participants) < len(previous.participant_indices)
                    )
                ):
                    # A replan cannot replace mandatory independent owners with a single check.
                    record_revision = previous.plan_revision
                    owner, participants = previous.owner_index, previous.participant_indices
                    requires_joint = False
            placement = retained.get(owner) if retained and owner is not None else None
            if placement and placement.native and index < len(prior):
                previous = prior[index]
                if (
                    previous.evidence
                    and (
                        (not was_joint and participants == [owner])
                        or (
                            was_joint
                            and len(participants) > 1
                            and retained
                            and all(i in retained and retained[i].native for i in participants)
                            and {retained[i].index for i in participants}
                            == set(previous.participant_indices)
                        )
                    )
                    and (previous.plan_revision, previous.owner_index)
                    == (placement.revision, placement.index)
                    and (previous.start_offset, previous.end_offset) == (start, end)
                    and previous.evidence.get("task_id") == placement.item
                    and previous.evidence.get("run_id") == placement.native.run
                    and previous.evidence.get("generation") == placement.native.generation
                ):
                    proof = previous.evidence
            values.append(
                dict(
                    objective_id=objective,
                    source_input_id=source,
                    source_revision=revision,
                    start_offset=start,
                    end_offset=end,
                    plan_revision=record_revision,
                    owner_index=owner,
                    participant_indices=participants,
                    joint_required=requires_joint,
                    evidence=proof,
                )
            )
    await connection.execute(
        delete(source_spans).where(
            source_spans.c.objective_id == objective, source_spans.c.source_revision.in_(grouped)
        )
    )
    if values:
        await connection.execute(insert(source_spans), values)


def unassigned_required(objective: str | ColumnElement[str]) -> ColumnElement[int]:
    spans, targets = source_spans.c, target_resolutions.c
    still_required = case(
        (has_replacements(objective), replacement_source().is_(None)), else_=true()
    )
    scoped = continued_sources(objective)
    owner = (
        select(targets.work_item_id)
        .where(
            targets.objective_id == spans.objective_id,
            targets.input_revision == objectives.c.input_revision,
            targets.proposal_index == spans.owner_index,
            targets.work_item_id.is_not(None),
        )
        .correlate(source_spans, objectives)
        .exists()
    )
    original = (
        select(func.count())
        .select_from(source_spans)
        .where(
            spans.objective_id == objective,
            spans.source_revision >= restore_input_floor(objective),
            ~optional_span(),
            still_required,
            or_(
                ~objectives.c.review_required,
                ~scoped.where(scoped.selected_columns.id == spans.source_input_id)
                .correlate(source_spans)
                .exists(),
            ),
            or_(spans.plan_revision.is_distinct_from(objectives.c.input_revision), ~owner),
        )
        .correlate(objectives)
        .scalar_subquery()
    )
    plan = (
        select(objectives.c.input_revision)
        .where(objectives.c.id == objective)
        .correlate(None)
        .scalar_subquery()
    )
    needed = required_targets(objective, plan)
    current_outcome = (
        select(plan_outcomes.c.proposal_index)
        .where(
            plan_outcomes.c.objective_id == requirements.c.objective_id,
            plan_outcomes.c.input_revision == objectives.c.input_revision,
            plan_outcomes.c.requirement_id == requirements.c.id,
            case(
                (
                    has_optional(objective),
                    plan_outcomes.c.proposal_index.in_(select(needed.c.proposal_index)),
                ),
                else_=true(),
            ),
            ~select(spans.source_input_id)
            .where(
                spans.objective_id == plan_outcomes.c.objective_id,
                spans.plan_revision == plan_outcomes.c.input_revision,
                spans.owner_index == plan_outcomes.c.proposal_index,
                ~optional_span(),
                still_required,
            )
            .correlate(plan_outcomes)
            .exists(),
        )
        .correlate(requirements, objectives)
        .exists()
    )
    proposed = (
        select(func.count())
        .select_from(requirements)
        .where(
            requirements.c.objective_id == objective,
            requirements.c.required.is_(True),
            requirements.c.owner_item_id.is_(None),
            current_outcome,
        )
        .correlate(objectives)
        .scalar_subquery()
    )
    return original + proposed


async def requirement_page(
    connection: AsyncConnection, objective: str, limit: int, cursor: str | None
) -> HyperRequirementPage:
    from zeekagent.adapters.storage.internal.persistence.hyperagent.report_evidence import (
        report_evidence,
    )

    version = (
        await connection.execute(
            select(
                objectives.c.input_revision,
                objectives.c.requirements_revision,
                objectives.c.review_required,
                has_replacements(objective),
            ).where(objectives.c.id == objective)
        )
    ).first()
    if not version:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination objective not found.", 404)
    revision, manifest_version, review_required, amended = version
    scope = await DirectoryCursor.for_query(
        connection, "source_requirements", f"{objective}:{revision}:{manifest_version}"
    )
    spans = source_spans.c
    statement = select(
        source_spans,
        optional_span().label("is_optional"),
        (replacement_source() if amended else literal(None)).label("replacement"),
    ).where(
        spans.objective_id == objective, spans.source_revision >= restore_input_floor(objective)
    )
    if cursor:
        after_revision, after_offset = map(int, scope.after(cursor).split(":"))
        statement = statement.where(
            tuple_(spans.source_revision, spans.start_offset) > (after_revision, after_offset)
        )
    rows = (
        (
            await connection.execute(
                statement.order_by(spans.source_revision, spans.start_offset).limit(limit + 1)
            )
        )
        .mappings()
        .all()
    )
    page = rows[:limit]
    if not page:
        return HyperRequirementPage(items=[], next_cursor=None)
    original = await original_texts(connection, objective, {row.source_input_id for row in page})
    replacement_ids = {row.replacement for row in page if row.replacement}
    revisions = (
        dict(
            (
                await connection.execute(
                    select(inputs.c.id, inputs.c.input_revision).where(
                        inputs.c.objective_id == objective, inputs.c.id.in_(replacement_ids)
                    )
                )
            )
            .tuples()
            .all()
        )
        if replacement_ids
        else {}
    )
    readmitted: set[str] = set()
    if review_required:
        scoped = continued_sources(objective)
        readmitted = set(
            await connection.scalars(scoped.where(scoped.selected_columns.id.in_(original)))
        )
    indices = {
        (row.plan_revision, index)
        for row in page
        if row.plan_revision == revision or row.source_input_id in readmitted
        for index in row.participant_indices
    }
    resolved = {}
    if indices:
        targets = target_resolutions.c
        for target in await connection.execute(
            select(
                targets.input_revision,
                targets.proposal_index,
                targets.outcome,
                targets.work_item_id,
                targets.workspace,
            ).where(
                targets.objective_id == objective,
                tuple_(targets.input_revision, targets.proposal_index).in_(indices),
            )
        ):
            space = target.workspace or {}
            resolved[target.input_revision, target.proposal_index] = HyperRequirementParticipant(
                outcome=target.outcome,
                task_id=target.work_item_id,
                workspace_id=space.get("id"),
                workspace_name=space.get("name"),
            )
    evidence_rows = (
        [row for row in page if row.source_input_id in readmitted] if review_required else page
    )
    live = await report_evidence(
        connection, objective, None if review_required else revision, evidence_rows
    )
    items = []
    for row in page:
        current = row.plan_revision == revision or row.source_input_id in readmitted
        members = (
            [
                resolved[row.plan_revision, i]
                for i in row.participant_indices
                if (row.plan_revision, i) in resolved
            ]
            if current
            else []
        )
        owner = resolved.get((row.plan_revision, row.owner_index)) if current else None
        item = HyperRequirement(
            id=f"{row.source_input_id}:{row.start_offset}:{row.end_offset}",
            source_input_id=row.source_input_id,
            input_revision=row.source_revision,
            start=row.start_offset,
            end=row.end_offset,
            text=original[row.source_input_id][row.start_offset : row.end_offset],
            required=not row.is_optional,
            owner_task_id=owner.task_id if owner else None,
            participants=members,
            separate_acceptance=current
            and not row.joint_required
            and len(row.participant_indices) > 1,
            state="unassigned",
        )
        if owner:
            if not owner.task_id or any(not member.task_id for member in members):
                item.state = "awaiting_workspace"
            elif row.joint_required:
                item.state = "joint_evidence_required"
            else:
                item.state = "awaiting_evidence"
        if row.evidence and current:
            if proofs := live.get((row.source_input_id, row.start_offset)):
                item.evidence, *item.peer_evidence = proofs
                item.state = "joint_verified" if row.joint_required else "local_verified"
            elif row.joint_required or (
                "task_id" in row.evidence
                and len(row.evidence.get("independent", {})) + 1 >= len(row.participant_indices)
            ):
                item.state = "evidence_stale"
        if review_required and row.source_input_id not in readmitted:
            item.state, item.evidence = "review_required", None
            item.peer_evidence = []
        elif row.replacement in revisions:
            item.state, item.evidence, item.required = "replaced", None, False
            item.owner_task_id, item.participants = None, []
            item.separate_acceptance, item.peer_evidence = False, []
            item.replacement_input_id = row.replacement
            item.replacement_input_revision = revisions[row.replacement]
        items.append(item)
    pending_joint = [
        item for item in items if item.state == "joint_evidence_required" and item.owner_task_id
    ]
    if pending_joint:
        from zeekagent.adapters.storage.internal.persistence.hyperagent.joint_evidence import (
            last_requirement_attempts,
        )

        observations = await last_requirement_attempts(
            connection,
            objective,
            {(item.owner_task_id, item.text) for item in pending_joint if item.owner_task_id},
        )
        for item in pending_joint:
            if item.owner_task_id:
                item.last_joint_attempt = observations.get((item.owner_task_id, item.text))
    last = page[-1]
    next_cursor = (
        scope.encode(f"{last.source_revision}:{last.start_offset}") if len(rows) > limit else None
    )
    return HyperRequirementPage(items=items, next_cursor=next_cursor)
