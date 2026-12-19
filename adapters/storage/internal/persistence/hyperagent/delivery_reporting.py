"""Retain the user's reporting choices independently of dispatch and acceptance authority."""

from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    notifications,
    objectives,
    transitions,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_batch_orders import factual_batch_report
from zeekagent.domain.hyper_inquiries import HyperReportReference
from zeekagent.domain.hyper_objectives import HyperInputSubmit
from zeekagent.domain.hyper_reporting import HyperDeliveryReporting, ReportPassage, project_text
from zeekagent.domain.serialization import utc_now

REPORTING = "delivery_reporting"
PREFIX = "delivery-report:"


async def original_factual_rollup(conn: AsyncConnection, goal: str) -> str | None:
    """Only the current original order can opt a batch into factual aggregation."""
    i, g = inputs.c, objectives.c
    original = await conn.scalar(
        select(i.text)
        .join(objectives, g.id == i.objective_id)
        .where(
            g.id == goal,
            g.input_revision == 1,
            i.input_revision == 1,
            i.issuer_kind == "user",
            restore_input_floor(goal) == 1,
        )
    )
    return factual_batch_report(original) if original else None


async def record_reporting(
    conn: AsyncConnection,
    goal: str,
    source: str,
    revision: int,
    body: HyperInputSubmit,
    passages: list[ReportPassage],
    now: str,
) -> None:
    if not passages:
        return
    request = HyperDeliveryReporting.combined(p.request for p in passages)
    snapshot: dict[str, Any] = {
        "ranges": [(p.start, p.end) for p in passages],
        "request": request.model_dump(mode="json"),
    }
    if body.continue_from:
        snapshot["selected"] = body.continue_from.model_dump(mode="json")
    await conn.execute(
        insert(transitions).values(
            id=PREFIX + source,
            objective_id=goal,
            scope_kind=REPORTING,
            scope_id=goal,
            cause_ref=source,
            expected_version=revision,
            input_revision=revision,
            database_epoch=body.database_epoch,
            action=REPORTING,
            status="recorded",
            coordinator_binding_snapshot=snapshot,
            created_at=now,
            updated_at=now,
        )
    )


async def reporting_records(
    conn: AsyncConnection,
    goal: str,
    sources: Sequence[str],
) -> dict[str, dict[str, Any]]:
    if not sources:
        return {}
    t = transitions.c
    rows = await conn.execute(
        select(t.cause_ref, t.coordinator_binding_snapshot).where(
            t.id.in_([PREFIX + source for source in sources]),
            t.scope_id == goal,
            t.objective_id == goal,
            t.scope_kind == REPORTING,
            t.action == REPORTING,
            t.status == "recorded",
        )
    )
    return dict(rows.tuples().all())


def work_from_record(text: str, record: dict[str, Any] | None) -> str:
    return project_text(text, record["ranges"]) if record else text


async def goal_reporting(conn: AsyncConnection, goal: str) -> HyperDeliveryReporting | None:
    t = transitions.c
    selected = await conn.scalars(
        select(t.coordinator_binding_snapshot["request"])
        .where(
            t.scope_kind == REPORTING,
            t.scope_id == goal,
            t.objective_id == goal,
            t.action == REPORTING,
            t.input_revision >= restore_input_floor(goal),
            t.status == "recorded",
        )
        .order_by(t.input_revision, t.id)
    )
    requests = [HyperDeliveryReporting.model_validate(row) for row in selected]
    return HyperDeliveryReporting.combined(requests) if requests else None


async def accept_reporting(
    tx: Transaction,
    goal: str,
    body: HyperInputSubmit,
    key: str,
    passages: list[ReportPassage],
    *,
    new_goal: bool,
) -> tuple[str, int, int]:
    from zeekagent.adapters.storage.internal.persistence.hyperagent.inquiries import (
        record_local_input,
    )

    conn = tx.connection
    now = utc_now().isoformat()
    g = objectives.c
    if not new_goal:
        await conn.execute(
            update(objectives).where(g.id == goal).values(version=g.version + 1, updated_at=now)
        )
    source, revision, version = await record_local_input(
        tx, goal, body, key, REPORTING, reporting=passages
    )
    await tx.append_event(
        EventDraft(
            type="hyper.objective.changed", payload={"objective_id": goal, "version": version}
        )
    )
    return source, revision, version


async def record_local_reporting(
    conn: AsyncConnection,
    goal: str,
    source: str,
    revision: int,
    body: HyperInputSubmit,
    passages: list[ReportPassage],
    now: str,
) -> None:
    if not passages:
        return
    from zeekagent.adapters.storage.internal.persistence.hyperagent.completion import (
        current_completion,
    )

    await record_reporting(conn, goal, source, revision, body, passages, now)
    if (
        await conn.scalar(select(objectives.c.closure).where(objectives.c.id == goal))
        == "completed"
    ):
        current = await current_completion(conn, goal)
        if current:
            # Editing the presentation of a valid delivery keeps its identity and read revision.
            reporting = await goal_reporting(conn, goal)
            assert reporting is not None
            await conn.execute(
                update(notifications)
                .where(notifications.c.id == current.id)
                .values(
                    source_refs=func.json_set(
                        notifications.c.source_refs,
                        "$.reporting",
                        func.json(reporting.model_dump_json()),
                    )
                )
            )


async def selected_report(
    conn: AsyncConnection, goal: str, source: str
) -> HyperReportReference | None:
    record = (await reporting_records(conn, goal, [source])).get(source, {})
    return (
        HyperReportReference.model_validate(record["selected"]) if record.get("selected") else None
    )
