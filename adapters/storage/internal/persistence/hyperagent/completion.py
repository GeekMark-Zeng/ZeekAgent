"""Close and publish one current objective revision using native, versioned workspace evidence."""

from collections.abc import Mapping, Sequence
from typing import Any

from sqlalchemy import func, or_, select, true, update
from sqlalchemy.dialects.sqlite import insert
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.internal.persistence.fork_tables import copy_snapshot_cursors
from zeekagent.adapters.storage.internal.persistence.hyperagent.delivery_reporting import (
    goal_reporting,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.directed_inputs import latest_input
from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_report import (
    execution_report,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import consumptions
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import valid_grants
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_batches import (
    supersede_stages,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_events import signal
from zeekagent.adapters.storage.internal.persistence.hyperagent.optional_sources import (
    RECHECK_COMPLETION,
    has_optional,
    optional_span,
    required_targets,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_membership import (
    RECHECK as RECHECK_PLAN,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.prerequisite_reads import (
    incomplete_handoffs,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import occupies_seat
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_evidence import (
    delivery_sources,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_replacements import (
    has_replacements,
    replacement_source,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    inputs,
    notifications,
    objectives,
    source_spans,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.task_queue import task_rows
from zeekagent.adapters.storage.internal.persistence.hyperagent.work_plan import (
    requested_start_pending,
    retain_deferred_tasks,
)
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction, database_epoch
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_objectives import HyperFinalNotice
from zeekagent.domain.hyper_tasks import HyperTaskDetail
from zeekagent.domain.runs import TERMINAL_STATUSES
from zeekagent.domain.serialization import content_digest, new_id, utc_now


async def workspace_manifest(connection: AsyncConnection, goal: str) -> dict[str, Any] | None:
    s, t = source_spans.c, target_resolutions.c
    current = (
        await connection.execute(
            select(
                objectives.c.input_revision,
                objectives.c.requirements_revision,
                has_optional(goal),
                has_replacements(goal),
            )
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
    revision, requirements_revision, with_optional, with_replacements = current
    necessary = required_targets(goal, revision) if with_optional else None
    floor = restore_input_floor(goal)
    # Most active plans still have missing receipts. Keep those checks ahead of reading proofs.
    missing = select(s.source_input_id).where(
        s.objective_id == goal,
        s.source_revision >= floor,
        or_(s.evidence.is_(None), s.plan_revision.is_distinct_from(revision)),
    )
    if with_replacements:
        missing = missing.where(replacement_source().is_(None))
    unassigned = select(t.proposal_index).where(
        t.objective_id == goal, t.input_revision == revision, t.work_item_id.is_(None)
    )
    epoch = await database_epoch(connection)
    pending = select(transitions.c.id).where(
        transitions.c.objective_id == goal,
        transitions.c.database_epoch == epoch,
        transitions.c.action != RECHECK_COMPLETION,
        or_(
            transitions.c.action.not_in(("recheck_handoff", "revalidate_delivery", RECHECK_PLAN)),
            transitions.c.input_revision == revision,
        ),
        transitions.c.status.in_(("pending", "held", "leased")),
    )
    planned = select(t.work_item_id).where(t.objective_id == goal, t.input_revision == revision)
    if necessary is not None:
        needed = select(necessary.c.proposal_index)
        missing = missing.where(~optional_span())
        unassigned = unassigned.where(t.proposal_index.in_(needed))
        planned = planned.where(t.proposal_index.in_(needed))
        unstarted_extras = (
            select(t.work_item_id)
            .join(work_items, work_items.c.id == t.work_item_id)
            .where(
                t.objective_id == goal,
                t.input_revision == revision,
                t.proposal_index.not_in(needed),
                work_items.c.session_id.is_(None),
            )
        )
        pending = pending.where(
            or_(
                transitions.c.scope_kind != "work_item",
                transitions.c.status == "leased",
                transitions.c.scope_id.not_in(unstarted_extras),
            )
        )
    # A checkpoint can release its execution slot while the original managed Run still
    # owns an unanswered question, an approval, a pause or a recovery decision.
    current_run = (
        (work_items.c.input_revision == revision)
        & (work_items.c.management_state == "managed")
        & assignments.c.status.in_(("active", "review_required"))
        & (assignments.c.generation == runs.c.generation)
        & runs.c.status.not_in(TERMINAL_STATUSES)
    )
    unfinished = (
        select(assignments.c.id)
        .select_from(
            work_items.join(assignments, assignments.c.work_item_id == work_items.c.id).join(
                runs, runs.c.id == assignments.c.run_id
            )
        )
        .where(work_items.c.objective_id == goal, or_(occupies_seat, current_run))
        .exists()
    )
    blockers: list[ColumnElement[bool]] = [
        missing.exists(),
        unassigned.exists(),
        pending.exists(),
        unfinished,
    ]
    if with_optional:
        blockers.append(requested_start_pending(goal, revision, epoch))
    if await connection.scalar(select(or_(*blockers))):
        return None
    joint_query = select(s.start_offset).where(
        s.objective_id == goal, s.source_revision >= floor, s.joint_required
    )
    if with_replacements:
        joint_query = joint_query.where(replacement_source().is_(None))
    incomplete, joint_required = (
        await connection.execute(
            select(incomplete_handoffs(goal, revision, necessary), joint_query.exists())
        )
    ).one()
    if incomplete:
        return None
    refs = []
    verified = set()
    joint_suppliers = set()
    reports: dict[str, dict[str, str]] = {}
    optional_reports: dict[str, dict[str, str]] = {}
    undelivered = 0
    last_source_revision = None
    sources = delivery_sources(
        check_joint=joint_required, with_optional=with_optional, with_replacements=with_replacements
    )
    async with connection.stream(sources, {"source_objective": goal}) as result:
        async for page in result.mappings().partitions(200):
            for row in page:
                proof = row.evidence
                ref = {
                    "source": row.source_input_id,
                    "start": row.start_offset,
                    "end": row.end_offset,
                }
                if row.is_optional:
                    ref["required"] = False
                    if not proof:
                        ref["state"] = "optional_not_delivered"
                        refs.append(ref)
                        undelivered += 1
                        continue
                else:
                    verified.add(proof["task_id"])
                if joint := proof.get("joint"):
                    if not row.is_optional:
                        joint_suppliers.add(joint["source"]["producer_task_id"])
                    destination = optional_reports if row.is_optional else reports
                    destination[joint["report_artifact_id"]] = {
                        "task_id": proof["task_id"],
                        "process_id": joint["process_id"],
                        "artifact_id": joint["report_artifact_id"],
                    }
                refs.append(
                    {
                        **ref,
                        "run_id": proof["run_id"],
                        "generation": proof["generation"],
                        "message_id": proof["message_id"],
                        "process_ids": proof["process_ids"],
                        "proof_digest": content_digest(proof),
                    }
                )
            last_source_revision = page[-1].source_revision
    if last_source_revision is None or undelivered == len(refs):
        return None
    required = set(await connection.scalars(planned))
    if (not required and not with_optional) or not (verified | joint_suppliers) <= required:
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
    manifest = {
        "input_revision": last_source_revision,
        "requirements_revision": requirements_revision,
        "outcomes": refs,
        "supporting": supporting,
        "joint_reports": list(reports.values()),
    }
    if with_optional:
        manifest["optional"] = {
            "undelivered": undelivered,
            "joint_reports": [
                report for key, report in optional_reports.items() if key not in reports
            ],
        }
    return manifest


async def delivery_manifest(
    connection: AsyncConnection,
    goal: str,
    *,
    tx: Transaction | None = None,
) -> dict[str, Any] | None:
    from zeekagent.adapters.storage.internal.persistence.hyperagent.synthesis import synthesis_state

    manifest = await workspace_manifest(connection, goal)
    if manifest:
        request = await goal_reporting(connection, goal)
        synthesis = await synthesis_state(connection, goal, manifest, request, tx=tx)
        if synthesis:
            if synthesis.status != "verified":
                return None
            manifest["synthesis"] = synthesis.model_dump(mode="json")
            manifest["outcomes"].append(
                {"kind": "synthesis", "requirement": "\n".join(synthesis.requirements)}
            )
    return manifest


def delivery_key(manifest: dict[str, Any]) -> str:
    if "optional" not in manifest or not any(r.get("required", True) for r in manifest["outcomes"]):
        return content_digest(manifest)
    # Pin optional results as observed at publication. Changes to them cannot revoke a valid
    # mandatory delivery or generate a second final notice for the same required versions.
    scope = {name: value for name, value in manifest.items() if name != "optional"}
    scope["outcomes"] = [
        {k: row[k] for k in ("source", "start", "end", "required")}
        if row.get("required") is False
        else row
        for row in manifest["outcomes"]
    ]
    return content_digest(scope)


async def publish_completion(
    tx: Transaction,
    work_item: str,
    *,
    evidence_changed: bool = False,
    check_acceptance: bool = True,
) -> None:
    from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_summary import (
        publish_execution_summary,
    )

    goal = await tx.connection.scalar(
        select(work_items.c.objective_id).where(work_items.c.id == work_item)
    )
    if goal:
        if check_acceptance:
            await publish_goal_completion(tx, goal, evidence_changed=evidence_changed)
        await publish_execution_summary(tx, goal)


async def publish_goal_completion(
    tx: Transaction, goal: str, *, evidence_changed: bool = False
) -> None:
    connection = tx.connection
    manifest = await delivery_manifest(connection, goal, tx=tx)
    if not manifest:
        if evidence_changed:
            # A partial result changes the visible checklist even while a peer is still waiting.
            version = await connection.scalar(
                update(objectives)
                .where(objectives.c.id == goal)
                .values(version=objectives.c.version + 1, updated_at=utc_now().isoformat())
                .returning(objectives.c.version)
            )
            await tx.append_event(
                EventDraft(
                    type="hyper.objective.changed",
                    payload={"objective_id": goal, "version": version},
                )
            )
        return
    now = utc_now().isoformat()
    signature = delivery_key(manifest)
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
            true()
            if published is not None or evidence_changed
            else objectives.c.closure != "completed",
        )
        .values(closure="completed", version=objectives.c.version + 1, updated_at=now)
        .returning(objectives.c.version)
    )
    if updated and "optional" in manifest:
        await retain_deferred_tasks(connection, goal, now)
    await supersede_stages(tx, goal, now, published)
    if published:
        await signal(tx, "hyper.notification.published", goal, published, revision)
        from zeekagent.adapters.storage.internal.persistence.hyperagent.experience_sources import (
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
                    notifications.c.batch_key == delivery_key(manifest),
                    notifications.c.status == "published",
                )
            )
        )
        .mappings()
        .first()
    )
    return final_notice({**row, "synthesis": manifest.get("synthesis")}) if row else None


_n = notifications.c
_optional_count = func.coalesce(_n.source_refs["optional"]["undelivered"].as_integer(), 0)
_notice_projection = select(
    _n.id,
    _n.created_at.label("published_at"),
    _n.source_refs["input_revision"].as_integer().label("input_revision"),
    _n.source_refs["requirements_revision"].as_integer().label("requirements_revision"),
    (func.json_array_length(_n.source_refs, "$.outcomes") - _optional_count).label("outcome_count"),
    _optional_count.label("unverified_optional_count"),
    _n.source_refs["joint_reports"].label("joint_reports"),
    _n.source_refs["optional"]["joint_reports"].label("optional_reports"),
    _n.source_refs["reporting"].label("reporting"),
)


def final_notice(row: Mapping[str, Any] | RowMapping) -> HyperFinalNotice:
    values = dict(row)
    extra = values.pop("optional_reports") or []
    values["joint_reports"] = [*(values["joint_reports"] or []), *extra]
    return HyperFinalNotice.model_validate(values)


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
        notice = final_notice(row)
        by_revision.setdefault(notice.input_revision, []).append(notice)
    return by_revision
