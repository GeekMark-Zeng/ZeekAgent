"""Close and publish one current objective revision using native, versioned workspace evidence."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, or_, select, true, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_objectives import HyperFinalNotice
from zeekagent.domain.hyper_tasks import HyperTaskDetail
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.modules.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.modules.storage.internal.persistence.fork_tables import copy_snapshot_cursors
from zeekagent.modules.storage.internal.persistence.hyperagent.delivery_reporting import (
    goal_reporting,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.directed_inputs import latest_input
from zeekagent.modules.storage.internal.persistence.hyperagent.execution_report import (
    execution_report,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_tables import consumptions
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_validity import valid_grants
from zeekagent.modules.storage.internal.persistence.hyperagent.notice_batches import (
    supersede_stages,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.notice_events import signal
from zeekagent.modules.storage.internal.persistence.hyperagent.prerequisite_reads import (
    incomplete_handoffs,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.seats import occupies_seat
from zeekagent.modules.storage.internal.persistence.hyperagent.source_evidence import (
    current_evidence,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    notifications,
    objectives,
    source_spans,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.task_queue import task_rows
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.transactions import Transaction, database_epoch


async def delivery_manifest(connection: AsyncConnection, goal: str) -> dict[str, Any] | None:
    s, t = source_spans.c, target_resolutions.c
    current = (
        await connection.execute(
            select(objectives.c.input_revision, objectives.c.requirements_revision)
            .join(
                inputs,
                (inputs.c.objective_id == objectives.c.id)
                & (inputs.c.input_revision == objectives.c.input_revision)
                & (inputs.c.issuer_kind == "user"),
            )
            .where(
                objectives.c.id == goal,
                objectives.c.intent == "active",
                ~objectives.c.review_required,
                inputs.c.delivery_state == "proposed",
            )
        )
    ).first()
    if not current:
        return None
    revision, requirements_revision = current
    floor = restore_input_floor(goal)
    # A partial plan is the common case. Only read the evidence set once every source has a receipt.
    missing = (
        select(s.source_input_id)
        .where(
            s.objective_id == goal,
            s.source_revision >= floor,
            or_(s.evidence.is_(None), s.plan_revision.is_distinct_from(revision)),
        )
        .exists()
    )
    unassigned = (
        select(t.proposal_index)
        .where(t.objective_id == goal, t.input_revision == revision, t.work_item_id.is_(None))
        .exists()
    )
    pending = (
        select(transitions.c.id)
        .where(
            transitions.c.objective_id == goal,
            transitions.c.database_epoch == await database_epoch(connection),
            or_(
                transitions.c.action.not_in(("recheck_handoff", "revalidate_delivery")),
                transitions.c.input_revision == revision,
            ),
            transitions.c.status.in_(("pending", "held", "leased")),
        )
        .exists()
    )
    unfinished = (
        select(assignments.c.id)
        .select_from(
            work_items.join(assignments, assignments.c.work_item_id == work_items.c.id).join(
                runs, runs.c.id == assignments.c.run_id
            )
        )
        .where(work_items.c.objective_id == goal, occupies_seat)
        .exists()
    )
    if await connection.scalar(select(or_(missing, unassigned, pending, unfinished))):
        return None
    if await connection.scalar(select(incomplete_handoffs(goal, revision))):
        return None
    rows = (
        (
            await connection.execute(
                select(
                    s.source_input_id,
                    s.source_revision,
                    s.start_offset,
                    s.end_offset,
                    s.plan_revision,
                    s.evidence,
                )
                .where(s.objective_id == goal, s.source_revision >= floor)
                .order_by(s.source_revision, s.start_offset)
            )
        )
        .mappings()
        .all()
    )
    if not rows:
        return None
    for index in range(0, len(rows), 200):
        page = rows[index : index + 200]
        if len(await current_evidence(connection, goal, revision, page)) != len(page):
            return None
    refs = []
    verified = set()
    joint_suppliers = set()
    reports = {}
    for row in rows:
        proof = row.evidence
        verified.add(proof["task_id"])
        if joint := proof.get("joint"):
            joint_suppliers.add(joint["source"]["producer_task_id"])
            reports[joint["report_artifact_id"]] = {
                "task_id": proof["task_id"],
                "process_id": joint["process_id"],
                "artifact_id": joint["report_artifact_id"],
            }
        refs.append(
            {
                "source": row.source_input_id,
                "start": row.start_offset,
                "end": row.end_offset,
                "run_id": proof["run_id"],
                "generation": proof["generation"],
                "message_id": proof["message_id"],
                "process_ids": proof["process_ids"],
                "proof_digest": content_digest(proof),
            }
        )
    planned = await connection.scalars(
        select(t.work_item_id).where(t.objective_id == goal, t.input_revision == revision)
    )
    required = set(planned)
    if not required or not (verified | joint_suppliers) <= required:
        return None
    supporting = []
    if extra := required - verified:
        details = (
            (
                await connection.execute(
                    task_rows(details=True)
                    .where(
                        work_items.c.id.in_(extra),
                        work_items.c.objective_id == goal,
                        work_items.c.management_state == "managed",
                        work_items.c.intent == "active",
                        workspaces.c.archived_at.is_(None),
                        workspaces.c.deleted_at.is_(None),
                        sessions.c.archived_at.is_(None),
                    )
                    .order_by(work_items.c.id)
                )
            )
            .mappings()
            .all()
        )
        if len(details) != len(extra):
            return None
        for info in details:
            task = HyperTaskDetail.model_validate(info)
            if task.activity != "execution_finished":
                return None
            report = await execution_report(connection, task)
            if (
                not report
                or not report.delivery
                or report.delivery.user_ended is not False
                or report.delivery.verification_status != "completed"
                or not report.verification_snapshot_id
                or not report.checks
                or any(c.required and c.status != "passed" for c in report.checks)
            ):
                return None
            cursor = copy_snapshot_cursors.c
            current_copy = (
                select(cursor.snapshot_id)
                .join(sessions, sessions.c.working_copy_id == cursor.working_copy_id)
                .where(
                    sessions.c.id == task.session_id,
                    sessions.c.archived_at.is_(None),
                    cursor.effect_epoch == cursor.snapshot_epoch,
                )
            )
            revoked = (
                select(consumptions.c.id)
                .where(
                    consumptions.c.run_id == task.run_id,
                    consumptions.c.generation == report.generation,
                    ~select(valid_grants.c.id)
                    .where(valid_grants.c.id == consumptions.c.handoff_id)
                    .exists(),
                )
                .exists()
            )
            if await connection.scalar(
                current_copy
            ) != report.verification_snapshot_id or await connection.scalar(select(revoked)):
                return None
            if task.id in joint_suppliers:
                # The versioned joint receipt already identifies the published file in the
                # notice. Verify its owner's current work above and retain the notice identity.
                continue
            supporting.append(
                {
                    "task_id": task.id,
                    "run_id": task.run_id,
                    "snapshot_id": report.verification_snapshot_id,
                    "reply": report.delivery.model_dump(mode="json"),
                }
            )
    return {
        "input_revision": max(row.source_revision for row in rows),
        "requirements_revision": requirements_revision,
        "outcomes": refs,
        "supporting": supporting,
        "joint_reports": list(reports.values()),
    }


async def publish_completion(tx: Transaction, work_item: str) -> None:
    connection = tx.connection
    goal = await connection.scalar(
        select(work_items.c.objective_id).where(work_items.c.id == work_item)
    )
    if not goal:
        return
    manifest = await delivery_manifest(connection, goal)
    if not manifest:
        return
    now = utc_now().isoformat()
    signature = content_digest(manifest)
    revision = manifest["input_revision"]
    if reporting := await goal_reporting(connection, goal):
        # Presentation instructions do not change the identity of the accepted evidence.
        manifest["reporting"] = reporting.model_dump(mode="json")
    # The authoritative recheck, closure and notification share the same short write transaction.
    # No model call, file read, timer or asynchronous publication can intervene.
    published = await connection.scalar(
        insert(notifications)
        .values(
            id=new_id("hnotice"),
            objective_id=goal,
            purpose="final",
            subject_kind="objective",
            subject_id=goal,
            priority=0,
            source_refs=manifest,
            batch_key=signature,
            first_received_at=now,
            due_at=now,
            max_due_at=now,
            semantic_revision=revision,
            status="published",
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_nothing()
        .returning(notifications.c.id)
    )
    updated = await connection.scalar(
        update(objectives)
        .where(
            objectives.c.id == goal,
            latest_input(objectives.c.id) == revision,
            true() if published is not None else objectives.c.closure != "completed",
        )
        .values(closure="completed", version=objectives.c.version + 1, updated_at=now)
        .returning(objectives.c.version)
    )
    await supersede_stages(tx, goal, now, published)
    if published:
        await signal(tx, "hyper.notification.published", goal, published, revision)
        from zeekagent.modules.storage.internal.persistence.hyperagent.experience_sources import (
            schedule_experiences,
        )

        await schedule_experiences(tx, goal, revision)
    if updated:
        await tx.append_event(
            EventDraft(
                type="hyper.objective.changed", payload={"objective_id": goal, "version": updated}
            )
        )


async def current_completion(connection: AsyncConnection, goal: str) -> HyperFinalNotice | None:
    manifest = await delivery_manifest(connection, goal)
    if not manifest:
        return None
    row = (
        (
            await connection.execute(
                _notice_projection.where(
                    notifications.c.objective_id == goal,
                    notifications.c.purpose == "final",
                    notifications.c.subject_kind == "objective",
                    notifications.c.subject_id == goal,
                    notifications.c.batch_key == content_digest(manifest),
                    notifications.c.status == "published",
                )
            )
        )
        .mappings()
        .first()
    )
    return (
        HyperFinalNotice.model_validate(dict(row) | {"joint_reports": row.joint_reports or []})
        if row
        else None
    )


_n = notifications.c
_notice_projection = select(
    _n.id,
    _n.created_at.label("published_at"),
    _n.source_refs["input_revision"].as_integer().label("input_revision"),
    _n.source_refs["requirements_revision"].as_integer().label("requirements_revision"),
    func.json_array_length(_n.source_refs, "$.outcomes").label("outcome_count"),
    _n.source_refs["joint_reports"].label("joint_reports"),
    _n.source_refs["reporting"].label("reporting"),
)


async def historical_completions(
    connection: AsyncConnection,
    goal: str,
    revisions: Sequence[int],
) -> dict[int, list[HyperFinalNotice]]:
    if not revisions:
        return {}
    n = notifications.c
    rows = await connection.execute(
        _notice_projection.where(
            n.objective_id == goal,
            n.purpose == "final",
            n.subject_kind == "objective",
            n.subject_id == goal,
            n.status.in_(("published", "restore_history")),
            n.semantic_revision.in_(revisions),
        ).order_by(n.created_at, n.id)
    )
    by_revision: dict[int, list[HyperFinalNotice]] = {}
    for row in rows.mappings():
        notice = HyperFinalNotice.model_validate(
            dict(row) | {"joint_reports": row.joint_reports or []}
        )
        by_revision.setdefault(notice.input_revision, []).append(notice)
    return by_revision
