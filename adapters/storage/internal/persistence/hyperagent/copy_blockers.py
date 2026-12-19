"""Return an unusable copy's reserved place while keeping the original Run eligible for repair."""

from typing import Any

from pydantic import JsonValue
from sqlalchemy import Select, func, select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_events import (
    publish_subject,
    subject_changed,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    task_requires_review,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    objectives,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction, database_epoch
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import working_copies
from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import new_id, utc_now

FAILED_COPY = ("failed", "unavailable")


def bound_copies() -> Select[tuple[Any, ...]]:
    c, a, w, g, r, s = (
        working_copies.c,
        assignments.c,
        work_items.c,
        objectives.c,
        runs.c,
        sessions.c,
    )
    return (
        select(
            c.id.label("subject"),
            c.status,
            c.session_id,
            c.version,
            func.max(1, jobs.c.attempts).label("revision"),
            g.id.label("goal"),
            w.id.label("task"),
            w.input_revision,
            r.id.label("run"),
            r.generation,
        )
        .select_from(
            working_copies.join(jobs, jobs.c.id == c.job_id)
            .join(
                sessions,
                (s.id == c.session_id)
                & (s.working_copy_id == c.id)
                & (s.workspace_id == c.workspace_id),
            )
            .join(workspaces, workspaces.c.id == s.workspace_id)
            .join(runs, r.session_id == s.id)
            .join(assignments, (a.run_id == r.id) & (a.generation == r.generation))
            .join(
                work_items,
                (w.id == a.work_item_id)
                & (w.session_id == s.id)
                & (w.workspace_id == c.workspace_id),
            )
            .join(objectives, g.id == w.objective_id)
        )
        .where(
            r.status == "queued",
            a.status == "active",
            w.management_state == "managed",
            ~task_requires_review(),
            g.intent != "stopped",
            w.intent != "stopped",
            s.deleted_at.is_(None),
            s.archived_at.is_(None),
            workspaces.c.deleted_at.is_(None),
            workspaces.c.archived_at.is_(None),
            a.run_limit_ref == r.snapshot_json["execution_limit_ref"].as_string(),
            w.development_id == r.snapshot_json["development_id"].as_string(),
            w.id == r.snapshot_json["execution_limit"]["work_item_id"].as_string(),
        )
    )


async def sync_copy_blocker(tx: Transaction, session: str, *, failed_only: bool = False) -> None:
    query = bound_copies().where(working_copies.c.session_id == session)
    if failed_only:
        query = query.where(working_copies.c.status.in_(FAILED_COPY))
    for row in (await tx.connection.execute(query)).mappings():
        await tx.append_event(
            EventDraft(
                type="hyper.task.changed",
                payload={
                    "objective_id": row.goal,
                    "task_id": row.task,
                    "generation": row.generation,
                    "source_version": row.version,
                    "run_status": "queued",
                },
            )
        )
        refs: dict[str, JsonValue] = {
            "task_id": row.task,
            "run_id": row.run,
            "generation": row.generation,
            "copy_id": row.subject,
        }
        if row.status not in FAILED_COPY:
            await subject_changed(tx, row.goal, "blocked", row.subject, refs)
            continue
        now = utc_now()
        await tx.connection.execute(
            insert(transitions)
            .values(
                id=new_id("hcontrol"),
                objective_id=row.goal,
                scope_kind="run",
                scope_id=row.run,
                action="release_dispatch_slot",
                cause_ref=row.subject,
                expected_version=row.revision,
                input_revision=row.input_revision,
                database_epoch=await database_epoch(tx.connection),
                status="accepted",
                created_at=now.isoformat(),
                updated_at=now.isoformat(),
            )
            .on_conflict_do_nothing()
        )
        await publish_subject(
            tx,
            row.goal,
            "blocked",
            row.subject,
            row.revision,
            refs,
            now,
        )
        tx.may_unblock_runs = True
