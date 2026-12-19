"""Detach private execution from its durable global responsibility on native session deletion."""

from sqlalchemy import and_, delete, or_, select, update

from zeekagent.adapters.storage.internal.persistence.cleanup_references import identities
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_membership import (
    retained_for_item,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_rules import (
    release_file_pins,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import (
    file_rules,
    granted_outputs,
    publications,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    dependencies,
    handoffs,
    inputs,
    mandates,
    objectives,
    plan_outcomes,
    requirements,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.events import EventDraft
from zeekagent.domain.serialization import utc_now


async def hold_incomplete_dispatch_history(tx: Transaction) -> None:
    # A previously accepted dispatch had both an owned requirement and a plan entry at
    # its recorded revision. Those records are retained even when a later plan replaces it.
    missing_source = (
        select(transitions.c.id)
        .select_from(
            transitions.outerjoin(work_items, work_items.c.id == transitions.c.scope_id)
            .outerjoin(requirements, requirements.c.id == work_items.c.goal_ref)
            .outerjoin(
                plan_outcomes,
                (
                    (plan_outcomes.c.objective_id == transitions.c.objective_id)
                    & (plan_outcomes.c.input_revision == transitions.c.input_revision)
                    & (plan_outcomes.c.requirement_id == work_items.c.goal_ref)
                ),
            )
        )
        .where(
            transitions.c.scope_kind == "work_item",
            transitions.c.action == "dispatch",
            transitions.c.status == "accepted",
            transitions.c.objective_id == objectives.c.id,
            or_(requirements.c.id.is_(None), plan_outcomes.c.requirement_id.is_(None)),
        )
        .exists()
    )
    changed = await tx.connection.execute(
        update(objectives)
        .where(objectives.c.review_required.is_(False), missing_source)
        .values(
            review_required=True,
            closure="open",
            version=objectives.c.version + 1,
            control_epoch=objectives.c.control_epoch + 1,
            updated_at=utc_now().isoformat(),
        )
        .returning(objectives.c.id, objectives.c.version)
    )
    for goal, version in changed:
        await tx.append_event(
            EventDraft(
                type="hyper.objective.changed", payload={"objective_id": goal, "version": version}
            )
        )


async def retire_session_bindings(tx: Transaction, session_ids: list[str]) -> None:
    if not session_ids:
        return
    now = utc_now().isoformat()
    retired = (
        select(sessions.c.id, sessions.c.workspace_id)
        .where(sessions.c.id.in_(identities(session_ids)), sessions.c.deleted_at.is_not(None))
        .cte("retired_sessions")
    )
    rows = (
        await tx.connection.execute(
            update(work_items)
            .where(
                work_items.c.workspace_id.in_(select(retired.c.workspace_id)),
                work_items.c.session_id.in_(select(retired.c.id)),
                work_items.c.management_state != "source_retired",
            )
            .values(
                development_id=None,
                management_state="source_retired",
                ready_since=None,
                closure="open",
                completion_ref=None,
                control_epoch=work_items.c.control_epoch + 1,
                version=work_items.c.version + 1,
                updated_at=now,
            )
            .returning(work_items.c.id, work_items.c.objective_id)
        )
    ).all()
    if not rows:
        return
    owned = identities([row.id for row in rows])
    retired_grants = (
        select(granted_outputs.c.rule_id)
        .join(handoffs, handoffs.c.id == granted_outputs.c.handoff_id)
        .where(or_(handoffs.c.producer_item_id.in_(owned), handoffs.c.recipient_item_id.in_(owned)))
    )
    pending_files = (
        select(file_rules.c.id)
        .select_from(
            publications.join(work_items, work_items.c.id == publications.c.work_item_id)
            .join(
                inputs,
                and_(
                    inputs.c.objective_id == work_items.c.objective_id,
                    inputs.c.input_revision == publications.c.input_revision,
                    inputs.c.issuer_kind == "user",
                ),
            )
            .join(
                file_rules,
                and_(
                    file_rules.c.input_id == inputs.c.id,
                    file_rules.c.path == publications.c.path,
                    file_rules.c.producer_workspace_id == work_items.c.workspace_id,
                ),
            )
        )
        .where(publications.c.work_item_id.in_(owned))
    )
    continued_files = (
        select(file_rules.c.id)
        .select_from(
            work_items.join(file_rules, file_rules.c.objective_id == work_items.c.objective_id)
        )
        .where(
            work_items.c.id.in_(owned),
            file_rules.c.status == "active",
            retained_for_item(work_items.c.input_revision, work_items.c.id),
        )
    )
    retired_rules = await tx.connection.scalars(
        update(file_rules)
        .where(
            file_rules.c.id.in_(retired_grants.union(pending_files, continued_files)),
            file_rules.c.status == "active",
        )
        .values(status="revoked", version=file_rules.c.version + 1, updated_at=now)
        .returning(file_rules.c.id)
    )
    await release_file_pins(tx.connection, retired_rules.all())
    # Accepted instructions and the dispatch journal stay in the objective. The assignment
    # is a live foreign key to a private Run which the native cleanup is about to remove.
    await tx.connection.execute(delete(assignments).where(assignments.c.work_item_id.in_(owned)))
    await tx.connection.execute(
        update(transitions)
        .where(
            transitions.c.scope_kind == "work_item",
            transitions.c.scope_id.in_(owned),
            transitions.c.status.in_(("pending", "held", "leased")),
        )
        .values(
            status="superseded",
            reason="session_retired",
            lease_token=None,
            version=transitions.c.version + 1,
            updated_at=now,
        )
    )
    await tx.connection.execute(
        update(mandates)
        .where(mandates.c.work_item_id.in_(owned), mandates.c.status == "active")
        .values(
            status="revoked",
            revocation_epoch=mandates.c.revocation_epoch + 1,
            version=mandates.c.version + 1,
            updated_at=now,
        )
    )
    await tx.connection.execute(
        update(handoffs)
        .where(
            or_(handoffs.c.producer_item_id.in_(owned), handoffs.c.recipient_item_id.in_(owned)),
            handoffs.c.status == "active",
        )
        .values(status="revoked", version=handoffs.c.version + 1, updated_at=now)
    )
    await tx.connection.execute(
        update(dependencies)
        .where(dependencies.c.upstream_id.in_(owned), dependencies.c.result_ref.is_not(None))
        .values(
            status="pending", result_ref=None, version=dependencies.c.version + 1, updated_at=now
        )
    )
    await tx.connection.execute(
        update(requirements)
        .where(requirements.c.owner_item_id.in_(owned))
        .values(
            evidence_refs=[],
            evidence_manifest_ref=None,
            version=requirements.c.version + 1,
            updated_at=now,
        )
    )
    changed = await tx.connection.execute(
        update(objectives)
        .where(objectives.c.id.in_(identities({row.objective_id for row in rows})))
        .values(closure="open", version=objectives.c.version + 1, updated_at=now)
        .returning(objectives.c.id, objectives.c.version)
    )
    for goal, version in changed:
        await tx.append_event(
            EventDraft(
                type="hyper.objective.changed", payload={"objective_id": goal, "version": version}
            )
        )
    tx.may_unblock_runs = True
