"""Attach a confirmed revision to its native run and send only newly assigned user passages."""

from collections import defaultdict

from sqlalchemy import insert, select
from sqlalchemy.engine import RowMapping

from zeekagent.domain.serialization import utc_now
from zeekagent.domain.tool_permissions import narrower_permission
from zeekagent.modules.contracts.api.coordination import ReceiverPassage
from zeekagent.modules.storage.internal.persistence.hyperagent.assigned_passages import (
    AcceptanceScope,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.directed_inputs import (
    Recipient,
    queue_delivery,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.plan_membership import (
    PREFIX,
    RECHECK,
    RETAIN,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.previous_placements import (
    PriorPlacement,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.receiver_passages import (
    acceptance_instruction,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    active_source_mandate,
    restrict_routes,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    mandates,
    source_spans,
    transitions,
)
from zeekagent.modules.storage.internal.persistence.run_access import (
    read_run_access,
    read_run_model_routes,
)
from zeekagent.modules.storage.internal.persistence.transactions import Transaction


async def continue_native_work(
    tx: Transaction, decision: RowMapping, retained: dict[int, PriorPlacement]
) -> None:
    conn, now = tx.connection, utc_now().isoformat()
    u, m, s = inputs.c, mandates.c, source_spans.c
    source = (
        await conn.execute(
            select(
                u.id,
                u.text,
                u.content_digest,
                u.input_revision,
                u.accepted_version,
                u.objective_id,
                u.request_epoch,
                m.allowed_model_routes,
                m.permission_ceiling,
            )
            .select_from(inputs.join(mandates, active_source_mandate))
            .where(u.id == decision["cause_ref"], u.objective_id == decision["objective_id"])
        )
    ).one()
    revision = source.input_revision
    additions: dict[int, list[ReceiverPassage]] = defaultdict(list)
    for index, start, end in await conn.execute(
        select(s.owner_index, s.start_offset, s.end_offset)
        .where(
            s.source_input_id == source.id,
            s.plan_revision == revision,
            s.owner_index.in_(retained),
            ~s.joint_required,
            s.source_revision == revision,
        )
        .order_by(s.start_offset)
    ):
        additions[index].append(
            ReceiverPassage(source.id, revision, start, end, source.text[start:end], True, False)
        )
    receipts = []
    for index, prior in retained.items():
        native = prior.native
        assert native is not None
        identity = f"{PREFIX}{native.assignment}:{revision}"
        receipt = dict(
            id=identity,
            objective_id=source.objective_id,
            scope_kind="work_item",
            scope_id=prior.item,
            cause_ref=source.id,
            input_revision=revision,
            expected_version=native.generation,
            action=RETAIN,
            status="accepted",
            database_epoch=source.request_epoch,
            created_at=now,
            updated_at=now,
            coordinator_binding_snapshot={"previous_plan": prior.revision, "run_id": native.run},
        )
        receipts.append(receipt)
        if native.status == "succeeded":
            # A run may have finished while the new plan was awaiting the coordinator.
            receipts.append(
                dict(
                    receipt,
                    id="evidence:" + identity,
                    cause_ref=native.run,
                    action=RECHECK,
                    status="pending",
                )
            )
        passages = tuple(additions.get(index, ()))
        if not passages:
            continue
        level, limit = await read_run_access(conn, native.session, native.run)
        permission = narrower_permission(level, source.permission_ceiling)
        routes = {}
        if limit and limit.work_item_id == prior.item:
            permission = narrower_permission(permission, limit.permission_level)
            allowed = await read_run_model_routes(conn, native.session, native.run)
            routes = restrict_routes(allowed, source.allowed_model_routes or {})
        scope = AcceptanceScope(
            review_id=identity,
            source_digest=source.content_digest,
            ranges=[(p.start, p.end) for p in passages],
        )
        await queue_delivery(
            conn,
            Recipient(prior.item, index, native.control_epoch, False, permission),
            objective=source.objective_id,
            source=source.id,
            revision=revision,
            plan_revision=revision,
            version=source.accepted_version,
            epoch=source.request_epoch,
            now=now,
            instruction=acceptance_instruction(passages),
            scope_refs=[scope.model_dump(mode="json")],
            request_key=f"acceptance:{identity}:{source.id}",
            routes=routes,
            index_route=(decision["coordinator_binding_snapshot"] or {}).get("index_route"),
        )
    await conn.execute(insert(transitions), receipts)
