"""Publish independently acknowledged decisions from committed, host-owned resources."""

from datetime import datetime
from typing import Any, Literal

from pydantic import JsonValue
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import notifications
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.events import EventDraft, StoredEvent
from zeekagent.domain.hyper_targets import HyperTargetResolution
from zeekagent.domain.serialization import content_digest, utc_now


def notice_id(*identity: str | int) -> str:
    return "hnotice_" + content_digest(list(identity))[7:39]


def subject_id(goal: str, kind: str, subject: str, refs: dict[str, JsonValue]) -> str:
    task = str(refs.get("task_id") or "")
    generation = int(str(refs.get("generation") or 0))
    if "copy_id" in refs:
        # A repaired or retried Run may share its predecessor's working copy and generation number.
        return notice_id(goal, kind, subject, task, generation, str(refs["run_id"]))
    return notice_id(goal, kind, subject, task, generation)


def notification_event(
    event: Literal["hyper.notification.published", "hyper.notification.changed"],
    goal: str,
    notice: str,
    revision: int,
    *,
    epoch: str,
) -> EventDraft:
    return EventDraft(
        type=event,
        payload={
            "database_epoch": epoch,
            "objective_id": goal,
            "notification_id": notice,
            "semantic_revision": revision,
        },
    )


async def signal(
    tx: Transaction,
    event: Literal["hyper.notification.published", "hyper.notification.changed"],
    goal: str,
    notice: str,
    revision: int,
) -> None:
    await tx.append_event(
        notification_event(event, goal, notice, revision, epoch=await tx.event_epoch())
    )


def subject_values(
    goal: str, kind: str, subject: str, revision: int, refs: dict[str, JsonValue], now: str
) -> dict[str, Any]:
    identity = subject_id(goal, kind, subject, refs)
    return dict(
        id=identity,
        objective_id=goal,
        purpose=kind,
        subject_kind=kind,
        subject_id=subject,
        priority=1,
        batch_key=identity,
        first_received_at=now,
        max_due_at=now,
        status="published",
        created_at=now,
        semantic_revision=revision,
        source_refs=refs,
        due_at=now,
        updated_at=now,
    )


async def publish_new_choices(tx: Transaction, choices: list[HyperTargetResolution]) -> None:
    # Each resolution has just been inserted with a fresh primary key in this transaction.
    notices = [
        subject_values(
            row.objective_id, "workspace_choice", row.id, row.version, {}, utc_now().isoformat()
        )
        for row in choices
    ]
    await tx.connection.execute(insert(notifications), notices)
    epoch = await tx.event_epoch()
    await tx.append_events(
        [
            notification_event(
                "hyper.notification.published",
                n["objective_id"],
                n["id"],
                n["semantic_revision"],
                epoch=epoch,
            )
            for n in notices
        ]
    )


async def publish_subject(
    tx: Transaction,
    goal: str,
    kind: str,
    subject: str,
    revision: int,
    refs: dict[str, JsonValue],
    instant: datetime,
) -> None:
    now = instant.isoformat()
    n = notifications.c
    values = subject_values(goal, kind, subject, revision, refs, now)
    accepted = await tx.connection.scalar(
        insert(notifications)
        .values(**values)
        .on_conflict_do_update(
            index_elements=[n.id],
            set_=dict(
                semantic_revision=revision,
                source_refs=refs,
                due_at=now,
                updated_at=now,
                created_at=now,
                version=n.version + 1,
            ),
            where=n.semantic_revision < revision,
        )
        .returning(n.id)
    )
    if accepted:
        await signal(tx, "hyper.notification.published", goal, accepted, revision)


async def subject_changed(
    tx: Transaction, goal: str, kind: str, subject: str, refs: dict[str, JsonValue] | None = None
) -> None:
    identity = subject_id(goal, kind, subject, refs or {})
    revision = await tx.connection.scalar(
        select(notifications.c.semantic_revision).where(notifications.c.id == identity)
    )
    if revision:
        await signal(tx, "hyper.notification.changed", goal, identity, revision)


async def workspace_event(
    tx: Transaction, goal: str, task: str, event: StoredEvent, subject: str
) -> None:
    if not event.run_id or not event.generation:
        return
    refs: dict[str, JsonValue] = {
        "task_id": task,
        "run_id": event.run_id,
        "generation": event.generation,
    }
    if event.type == "approval.request":
        await publish_subject(
            tx,
            goal,
            "approval",
            subject,
            int(str(event.payload["request_version"])),
            refs,
            event.timestamp,
        )
    elif event.type == "input.request":
        # A question's original prompt and schema are immutable within its generation.
        await publish_subject(tx, goal, "question", subject, 1, refs, event.timestamp)
    elif event.type in {"approval.resolved", "input.accepted"}:
        kind = "approval" if event.type == "approval.resolved" else "question"
        await subject_changed(tx, goal, kind, subject, refs)
    elif event.type in {"run.status", "run.finished"} and event.payload.get("status") in {
        "failed",
        "recovery_required",
    }:
        await publish_subject(
            tx,
            goal,
            "blocked",
            event.run_id,
            int(str(event.payload["version"])),
            refs,
            event.timestamp,
        )
