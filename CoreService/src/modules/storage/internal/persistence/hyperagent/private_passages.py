"""Keep addressed passages with the work item authorized by their original delivery."""

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sqlalchemy import JSON, Integer, bindparam, case, func, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.serialization import content_digest
from zeekagent.modules.contracts.api.coordination import ReceiverPassage
from zeekagent.modules.storage.internal.persistence.hyperagent.execution_references import (
    result_scopes,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.receiver_passages import (
    followup_instruction,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    active_input_mandate,
    direct_command,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    mandates,
    source_spans,
    target_resolutions,
    transitions,
    work_items,
)

if TYPE_CHECKING:
    from zeekagent.modules.storage.internal.persistence.hyperagent.previous_placements import (
        PriorPlacement,
    )


@dataclass(frozen=True)
class PrivateDelivery:
    ticket: str
    source: str
    ranges: tuple[tuple[int, int], ...]
    delivered: bool
    backfill: dict[str, Any] | None


async def original_deliveries(
    conn: AsyncConnection, goal: str, revision: int, epoch: str, items: set[str]
) -> dict[str, list[PrivateDelivery]]:
    """An empty entry records a private responsibility whose receipt could not be validated."""
    s, p, u = source_spans.c, target_resolutions.c, inputs.c
    by_recipient: dict[tuple[str, str], list[tuple[int, int]]] = defaultdict(list)
    result: dict[str, list[PrivateDelivery]] = {}
    for item, source, start, end, index, peers, unconfirmed in await conn.execute(
        select(
            p.work_item_id,
            s.source_input_id,
            s.start_offset,
            s.end_offset,
            s.owner_index,
            s.participant_indices,
            (s.joint_required | (s.source_revision != u.input_revision)).label("unconfirmed"),
        )
        .select_from(
            source_spans.join(
                target_resolutions,
                (p.objective_id == s.objective_id)
                & (p.input_revision == s.plan_revision)
                & (p.proposal_index == s.owner_index),
            ).join(inputs, (u.id == s.source_input_id) & (u.objective_id == s.objective_id))
        )
        .where(
            s.objective_id == goal,
            s.plan_revision == revision,
            p.work_item_id.in_(items),
            s.source_input_id != p.source_input_id,
            u.issuer_kind == "user",
            u.delivery_state == "addressed",
        )
        .order_by(s.start_offset)
    ):
        result.setdefault(item, [])
        if not unconfirmed and peers == [index]:
            by_recipient[item, source].append((start, end))
    if not by_recipient:
        return result
    c = inputs.alias("original_delivery_command")
    t, w = transitions.c, work_items.c
    snapshot = t.coordinator_binding_snapshot
    legacy = snapshot["source_ranges"].as_string().is_(None)
    receipts = await conn.execute(
        select(
            t.id,
            t.scope_id,
            t.status,
            snapshot,
            u.id.label("source"),
            u.input_revision,
            u.content_digest,
            case((legacy, u.text)).label("original"),
            case((legacy, c.c.text)).label("instruction"),
            c.c.content_digest.label("command_digest"),
            mandates.c.scope_refs,
        )
        .select_from(
            inputs.join(c, c.c.parent_input_id == u.id)
            .join(mandates, active_input_mandate(c))
            .join(transitions, t.cause_ref == c.c.id)
            .join(work_items, w.id == t.scope_id)
        )
        .where(
            c.c.work_item_id.in_(result),
            direct_command(c),
            u.objective_id == goal,
            c.c.objective_id == goal,
            t.objective_id == goal,
            w.objective_id == goal,
            u.issuer_kind == "user",
            u.delivery_state == "addressed",
            u.work_item_id.is_(None),
            u.input_revision >= restore_input_floor(goal),
            u.request_epoch == epoch,
            c.c.request_epoch == epoch,
            t.database_epoch == epoch,
            c.c.input_revision == u.input_revision,
            t.scope_kind == "work_item",
            t.scope_id == c.c.work_item_id,
            t.action == "deliver_input",
            c.c.delivery_state == t.status,
            (t.status == "delivered")
            | (
                t.status.in_(("pending", "held"))
                & (t.input_revision == revision)
                & (t.expected_version == w.control_epoch)
            ),
        )
    )
    for row in receipts:
        if not (scoped := by_recipient.get((row.scope_id, row.source))):
            continue
        ranges = tuple(scoped)
        binding = row.coordinator_binding_snapshot or {}
        if not isinstance(binding, dict):
            continue
        recorded = [list(bounds) for bounds in ranges]
        backfill = None
        if "source_ranges" in binding:
            if (
                binding["source_ranges"] != recorded
                or binding.get("source_digest") != row.content_digest
            ):
                continue
        else:
            if (
                binding.get("source_digest", row.content_digest) != row.content_digest
                or row.original is None
                or content_digest(row.original) != row.content_digest
            ):
                continue
            if not all(0 <= start < end <= len(row.original) for start, end in ranges):
                continue
            passages = tuple(
                ReceiverPassage(
                    row.source, row.input_revision, start, end, row.original[start:end], True, False
                )
                for start, end in ranges
            )
            try:
                instruction = followup_instruction(passages, result_scopes(row.scope_refs))
            except ServiceError:
                continue
            if instruction != row.instruction or content_digest(instruction) != row.command_digest:
                continue
            backfill = {**binding, "source_ranges": recorded, "source_digest": row.content_digest}
        result[row.scope_id].append(
            PrivateDelivery(row.id, row.source, ranges, row.status == "delivered", backfill)
        )
    return result


async def retain_deliveries(
    conn: AsyncConnection, goal: str, revision: int, retained: dict[int, "PriorPlacement"], now: str
) -> None:
    s, t = source_spans.c, transitions.c
    passages: list[dict[str, Any]] = []
    tickets: list[dict[str, Any]] = []
    for index, prior in retained.items():
        for receipt in prior.private:
            native = prior.native if receipt.delivered else None
            passages.extend(
                dict(
                    source=receipt.source,
                    start=start,
                    end=end,
                    old_plan=prior.revision,
                    old_index=prior.index,
                    new_index=index,
                    participants=[index],
                    item=prior.item,
                    run=native.run if native else None,
                    generation=native.generation if native else None,
                )
                for start, end in receipt.ranges
            )
            if not receipt.delivered or receipt.backfill is not None:
                tickets.append(
                    dict(
                        ticket=receipt.ticket,
                        next_plan=None if receipt.delivered else revision,
                        binding=receipt.backfill,
                    )
                )
    if passages:
        same_proof = (
            (s.evidence["task_id"].as_string() == bindparam("item"))
            & (s.evidence["run_id"].as_string() == bindparam("run"))
            & (s.evidence["generation"].as_integer() == bindparam("generation"))
        )
        await conn.execute(
            update(source_spans)
            .where(
                s.objective_id == goal,
                s.source_input_id == bindparam("source"),
                s.start_offset == bindparam("start"),
                s.end_offset == bindparam("end"),
                s.plan_revision == bindparam("old_plan"),
                s.owner_index == bindparam("old_index"),
            )
            .values(
                plan_revision=revision,
                owner_index=bindparam("new_index"),
                participant_indices=bindparam("participants", type_=JSON),
                evidence=case((same_proof, s.evidence)),
            ),
            passages,
        )
    if tickets:
        await conn.execute(
            update(transitions)
            .where(t.id == bindparam("ticket"))
            .values(
                input_revision=func.coalesce(
                    bindparam("next_plan", type_=Integer), t.input_revision
                ),
                coordinator_binding_snapshot=func.coalesce(
                    bindparam("binding", type_=JSON(none_as_null=True)),
                    t.coordinator_binding_snapshot,
                ),
                updated_at=now,
                version=t.version + 1,
            ),
            tickets,
        )
