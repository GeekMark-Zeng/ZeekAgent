"""Keep original outcomes independent from the coordinator's allocation of work."""

from collections import defaultdict

from pydantic import JsonValue
from sqlalchemy import delete, func, insert, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_planning import HyperSourceAssignment
from zeekagent.domain.hyper_requirements import (
    HyperRequirement,
    HyperRequirementEvidence,
    HyperRequirementPage,
    HyperRequirementParticipant,
)
from zeekagent.domain.hyper_source_text import source_passages
from zeekagent.domain.serialization import canonical_json
from zeekagent.modules.storage.internal.persistence.hyperagent.directory import DirectoryCursor
from zeekagent.modules.storage.internal.persistence.hyperagent.source_inputs import original_texts
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    plan_outcomes,
    requirements,
    source_spans,
    target_resolutions,
)


async def acceptance_instructions(connection: AsyncConnection, item: str) -> str:
    t, s = target_resolutions.c, source_spans.c
    rows = (
        await connection.execute(
            select(
                s.objective_id, s.source_input_id, s.start_offset, s.end_offset, s.joint_required
            )
            .select_from(
                target_resolutions.join(
                    source_spans,
                    (s.objective_id == t.objective_id)
                    & (s.owner_index == t.proposal_index)
                    & (s.plan_revision == t.input_revision),
                ).join(objectives, objectives.c.id == s.objective_id)
            )
            .where(t.work_item_id == item, s.plan_revision == objectives.c.input_revision)
            .order_by(s.source_revision, s.start_offset)
        )
    ).all()
    if not rows:
        return ""
    texts = await original_texts(
        connection, rows[0].objective_id, {r.source_input_id for r in rows}
    )
    duties: list[JsonValue] = [
        {
            "original_outcome": texts[row.source_input_id][row.start_offset : row.end_offset],
            "joint": row.joint_required,
        }
        for row in rows
    ]
    return (
        "\nOriginal outcomes assigned for acceptance. Cite the exact outcome and its own current "
        "evidence in acceptance_items. A joint outcome requires the actual participants together:\n"
        + canonical_json(duties)
    )


async def assign_sources(
    connection: AsyncConnection,
    objective: str,
    plan_revision: int,
    claims: list[HyperSourceAssignment],
) -> None:
    grouped: dict[int, list[HyperSourceAssignment]] = defaultdict(list)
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
        )
        .where(
            source_spans.c.objective_id == objective, source_spans.c.source_revision.in_(grouped)
        )
        .order_by(source_spans.c.source_input_id, source_spans.c.start_offset)
    ):
        old[row.source_input_id].append(row)
    values = []
    for source, revision, text in messages:
        prior = old[source]
        boundaries = (i for row in prior for i in (row.start_offset, row.end_offset))
        index = 0
        for start, end, claim in source_passages(text, grouped[revision], boundaries):
            while index < len(prior) and prior[index].end_offset <= start:
                index += 1
            was_joint = (
                index < len(prior)
                and prior[index].start_offset <= start
                and prior[index].joint_required
            )
            participants = claim.participant_indices if claim else []
            values.append(
                dict(
                    objective_id=objective,
                    source_input_id=source,
                    source_revision=revision,
                    start_offset=start,
                    end_offset=end,
                    plan_revision=plan_revision,
                    owner_index=claim.owner_index if claim else None,
                    participant_indices=participants,
                    joint_required=was_joint or len(participants) > 1,
                )
            )
    await connection.execute(
        delete(source_spans).where(
            source_spans.c.objective_id == objective, source_spans.c.source_revision.in_(grouped)
        )
    )
    await connection.execute(insert(source_spans), values)


def unassigned_required(objective: str) -> ColumnElement[int]:
    spans, targets = source_spans.c, target_resolutions.c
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
            or_(spans.plan_revision.is_distinct_from(objectives.c.input_revision), ~owner),
        )
        .correlate(objectives)
        .scalar_subquery()
    )
    proposed = (
        select(func.count())
        .select_from(
            plan_outcomes.join(requirements, requirements.c.id == plan_outcomes.c.requirement_id)
        )
        .where(
            plan_outcomes.c.objective_id == objective,
            plan_outcomes.c.input_revision == objectives.c.input_revision,
            requirements.c.required.is_(True),
            requirements.c.owner_item_id.is_(None),
            ~select(spans.source_input_id)
            .where(
                spans.objective_id == plan_outcomes.c.objective_id,
                spans.plan_revision == plan_outcomes.c.input_revision,
                spans.owner_index == plan_outcomes.c.proposal_index,
            )
            .correlate(plan_outcomes)
            .exists(),
        )
        .correlate(objectives)
        .scalar_subquery()
    )
    return original + proposed


async def requirement_page(
    connection: AsyncConnection, objective: str, limit: int, cursor: str | None
) -> HyperRequirementPage:
    from zeekagent.modules.storage.internal.persistence.hyperagent.source_evidence import (
        current_evidence,
    )

    version = (
        await connection.execute(
            select(
                objectives.c.input_revision,
                objectives.c.requirements_revision,
                objectives.c.review_required,
            ).where(objectives.c.id == objective)
        )
    ).first()
    if not version:
        raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Coordination objective not found.", 404)
    revision, manifest_version, review_required = version
    scope = await DirectoryCursor.for_query(
        connection, "source_requirements", f"{objective}:{revision}:{manifest_version}"
    )
    spans = source_spans.c
    statement = select(source_spans).where(spans.objective_id == objective)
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
    indices = {
        index for row in page if row.plan_revision == revision for index in row.participant_indices
    }
    resolved = {}
    if indices:
        targets = target_resolutions.c
        for target in await connection.execute(
            select(
                targets.proposal_index, targets.outcome, targets.work_item_id, targets.workspace
            ).where(
                targets.objective_id == objective,
                targets.input_revision == revision,
                targets.proposal_index.in_(indices),
            )
        ):
            space = target.workspace or {}
            resolved[target.proposal_index] = HyperRequirementParticipant(
                outcome=target.outcome,
                task_id=target.work_item_id,
                workspace_id=space.get("id"),
                workspace_name=space.get("name"),
            )
    live = await current_evidence(connection, objective, revision, page)
    items = []
    for row in page:
        current = row.plan_revision == revision
        members = [resolved[i] for i in row.participant_indices if i in resolved] if current else []
        owner = resolved.get(row.owner_index) if current else None
        item = HyperRequirement(
            id=f"{row.source_input_id}:{row.start_offset}:{row.end_offset}",
            source_input_id=row.source_input_id,
            input_revision=row.source_revision,
            start=row.start_offset,
            end=row.end_offset,
            text=original[row.source_input_id][row.start_offset : row.end_offset],
            owner_task_id=owner.task_id if owner else None,
            participants=members,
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
            if (row.source_input_id, row.start_offset) in live:
                item.evidence = HyperRequirementEvidence.model_validate(row.evidence)
                item.state = "joint_verified" if row.joint_required else "local_verified"
            else:
                item.state = "evidence_stale"
        if review_required:
            item.state, item.evidence = "review_required", None
        items.append(item)
    last = page[-1]
    next_cursor = (
        scope.encode(f"{last.source_revision}:{last.start_offset}") if len(rows) > limit else None
    )
    return HyperRequirementPage(items=items, next_cursor=next_cursor)
