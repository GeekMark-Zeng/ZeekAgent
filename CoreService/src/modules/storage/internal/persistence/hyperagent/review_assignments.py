"""Commit a reviewed responsibility and deliver only its authenticated original passages."""

from collections import defaultdict

from sqlalchemy import select, update

from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_inquiries import (
    HyperAcceptanceAssignment,
    HyperReportReference,
    ProposedAcceptanceOwner,
)
from zeekagent.domain.hyper_requirements import HyperRequirementParticipant
from zeekagent.domain.serialization import content_digest, utc_now
from zeekagent.domain.tool_permissions import narrower_permission
from zeekagent.modules.contracts.api.coordination import CoordinationInput, ReceiverPassage
from zeekagent.modules.storage.internal.persistence.hyperagent.assigned_passages import (
    AcceptanceScope,
    record_transfer,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.assignment_options import (
    AssignmentOptions,
    invalid,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.directed_inputs import (
    Recipient,
    queue_delivery,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.execution_settings import (
    read_settings,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.receiver_passages import (
    acceptance_instruction,
    receiver_passages,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    source_spans,
)
from zeekagent.modules.storage.internal.persistence.run_access import read_run_access
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.transactions import Transaction


async def apply_assignments(
    tx: Transaction,
    goal: str,
    plan: int,
    epoch: str,
    review: str,
    options: AssignmentOptions,
    choices: list[ProposedAcceptanceOwner],
    refs: list[HyperReportReference],
) -> list[HyperAcceptanceAssignment]:
    conn, now = tx.connection, utc_now().isoformat()
    origin = (
        await conn.execute(
            select(inputs.c.text, inputs.c.content_digest).where(
                inputs.c.id == options.source, inputs.c.objective_id == goal
            )
        )
    ).one()
    if origin.content_digest != content_digest(origin.text):
        raise invalid("source_revision_changed")
    source = CoordinationInput(goal, options.source, plan, origin.text)
    receipts = []
    by_index = {task.proposal_index: task for task in options.tasks.values()}
    roles: dict[str, dict[str, bool]] = defaultdict(dict)
    recipients: dict[str, set[tuple[str, int, int]]] = defaultdict(set)
    for choice in choices:
        gap = options.gaps[choice.requirement_id]
        owner = options.tasks[choice.owner_task_id]
        members = sorted(
            choice.participant_task_ids, key=lambda member: options.tasks[member].proposal_index
        )
        joint = (
            gap.joint_required
            or len({options.tasks[member].workspace_id for member in members}) > 1
        )
        changed = await conn.execute(
            update(source_spans)
            .where(
                source_spans.c.objective_id == goal,
                source_spans.c.source_input_id == gap.source_input_id,
                source_spans.c.start_offset == gap.start_offset,
                source_spans.c.end_offset == gap.end_offset,
                source_spans.c.owner_index.is_not_distinct_from(gap.owner_index),
            )
            .values(
                plan_revision=plan,
                owner_index=owner.proposal_index,
                participant_indices=[options.tasks[m].proposal_index for m in members],
                joint_required=joint,
                evidence=None,
            )
        )
        if changed.rowcount != 1:
            raise invalid("assignment_scope_changed")
        previous = None
        if gap.owner_index is not None:
            old = by_index[gap.owner_index]
            roles[old.id][choice.requirement_id] = False
            previous = HyperRequirementParticipant(
                task_id=old.id,
                workspace_id=old.workspace_id,
                workspace_name=old.workspace_name,
                outcome=old.outcome,
            )
            await record_transfer(
                tx,
                goal=goal,
                requirement=choice.requirement_id,
                review=review,
                plan=plan,
                version=options.manifest_revision,
                epoch=epoch,
                now=now,
            )
        receipts.append(
            HyperAcceptanceAssignment(
                requirement_id=choice.requirement_id,
                text=gap.quote,
                owner_task_id=owner.id,
                owner_outcome=owner.outcome,
                owner_workspace_name=owner.workspace_name,
                participant_task_ids=members,
                source_report_id=refs[choice.source_number - 1].id,
                previous_owner=previous,
            )
        )
        roles[owner.id][choice.requirement_id] = True
        for member in members:
            recipients[member].add((gap.source_input_id, gap.start_offset, gap.end_offset))

    version = await conn.scalar(
        update(objectives)
        .where(objectives.c.id == goal)
        .values(
            requirements_revision=objectives.c.requirements_revision + 1,
            version=objectives.c.version + 1,
            updated_at=now,
        )
        .returning(objectives.c.version)
    )
    assert version is not None
    for member, ranges in recipients.items():
        settings = await read_settings(conn, member, routes=True)
        if not settings.active or not settings.routes:
            raise invalid("source_dispatch_not_authorized")
        # Reuse the first-dispatch checks, including the exact workspace specified by each excerpt.
        admitted = await receiver_passages(conn, member, source, assigned_ranges=ranges)
        by_id = {f"{p.input_id}:{p.start}:{p.end}": p for p in admitted}
        if len(by_id) != len(ranges):
            raise invalid("source_receiver_mismatch")
        if member not in roles or not settings.session:
            # Initial dispatch includes current duties. Supporting tasks keep their executions.
            continue
        if not settings.run:
            raise invalid("execution_scope_changed")
        level, limit = await read_run_access(conn, settings.session, settings.run)
        if not limit or limit.work_item_id != member:
            raise invalid("run_limit_unverified")
        target = Recipient(
            member,
            options.tasks[member].proposal_index,
            settings.control_epoch,
            False,
            narrower_permission(level, limit.permission_level),
        )
        notify_run = None
        if False in roles[member].values() and settings.generation:
            # A handover notice is useful inside an existing execution, including one waiting
            # for the user's decision. Never start another turn just to tell a former owner.
            live = await conn.scalar(
                select(runs.c.id).where(
                    runs.c.id == settings.run,
                    runs.c.generation == settings.generation,
                    runs.c.status.in_(
                        ("queued", "running", "waiting_input", "waiting_approval", "paused")
                    ),
                )
            )
            if live:
                notify_run = (settings.run, settings.generation)
        groups: dict[tuple[str, bool], list[ReceiverPassage]] = defaultdict(list)
        for key, owns in roles[member].items():
            passage = by_id[key]
            if passage.acceptance_owner != owns:
                raise invalid("source_receiver_mismatch")
            if owns or notify_run:
                groups[passage.input_id, owns].append(passage)
        for (identity, owns), excerpts in groups.items():
            ordered = tuple(sorted(excerpts, key=lambda p: p.start))
            pinned = AcceptanceScope(
                review_id=review,
                source_digest=options.gaps[
                    f"{identity}:{ordered[0].start}:{ordered[0].end}"
                ].content_digest,
                ranges=[(p.start, p.end) for p in ordered],
                release_on_run=None if owns else notify_run,
            )
            purpose = "acceptance" if owns else "release-acceptance"
            await queue_delivery(
                conn,
                target,
                objective=goal,
                source=identity,
                revision=ordered[0].revision,
                plan_revision=plan,
                version=version,
                epoch=epoch,
                now=now,
                instruction=acceptance_instruction(ordered, released=not owns),
                scope_refs=[pinned.model_dump(mode="json")],
                request_key=f"{purpose}:{review}:{member}:{identity}",
                routes=settings.routes,
            )
    await tx.append_event(
        EventDraft(
            type="hyper.objective.changed", payload={"objective_id": goal, "version": version}
        )
    )
    tx.may_unblock_runs = True
    return receipts
