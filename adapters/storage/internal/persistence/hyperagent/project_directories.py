"""Match accepted directory jobs only to the unresolved proposals that requested them."""

from collections import defaultdict
from collections.abc import Mapping

from sqlalchemy import insert, select
from sqlalchemy.engine import RowMapping

from zeekagent.adapters.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    plan_outcomes,
    requirements,
    target_resolutions,
    transitions,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.workspace_registration import (
    WorkspaceRegistrationJournal,
)
from zeekagent.adapters.storage.internal.persistence.job_tables import jobs
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.domain.hyper_workspace_registration import (
    DirectoryInspection,
    WorkspaceRegistrationJobResult,
)
from zeekagent.domain.serialization import utc_now

ACTION = "bind_project_directory"


async def link_directories(
    tx: Transaction,
    decision: RowMapping,
    inspections: Mapping[str, DirectoryInspection],
    registrations: WorkspaceRegistrationJournal,
) -> None:
    target = target_resolutions.c
    source = decision["cause_ref"]
    accepted = (
        await tx.connection.execute(
            select(target.id, target.workspace_reference, inputs.c.control_epoch)
            .join(inputs, inputs.c.id == target.source_input_id)
            .where(
                target.objective_id == decision["objective_id"],
                target.input_revision == decision["input_revision"],
                target.source_input_id == source,
                target.state == "needs_reference",
                target.version == 1,
            )
        )
    ).all()
    by_reference = defaultdict(list)
    for row in accepted:
        by_reference[row.workspace_reference].append(row)
    now = utc_now().isoformat()
    for reference, matches in by_reference.items():
        capture = inspections.get(reference)
        if capture is None or capture.request.source_input_id != source:
            continue
        result = await registrations.record_directory(
            tx,
            decision["objective_id"],
            decision["input_revision"],
            matches[0].control_epoch,
            capture,
        )
        if result is None:
            continue
        job_id = str(result.body["job_id"])
        await tx.connection.execute(
            insert(transitions),
            [
                dict(
                    id="hprojectdir_" + target.id,
                    objective_id=decision["objective_id"],
                    action=ACTION,
                    status="accepted",
                    scope_kind="target",
                    scope_id=target.id,
                    cause_ref=job_id,
                    expected_version=1,
                    input_revision=decision["input_revision"],
                    database_epoch=decision["database_epoch"],
                    version=1,
                    created_at=now,
                    updated_at=now,
                )
                for target in matches
            ],
        )
        # An explicit registration through the public API may have completed before planning.
        # Reuse its result only if the host still observes that same physical directory.
        if capture.binding and capture.binding.identity is not None:
            prior = await tx.connection.scalar(
                select(jobs.c.snapshot_json["result"]).where(
                    jobs.c.id == job_id, jobs.c.status == "succeeded"
                )
            )
            if prior:
                saved = WorkspaceRegistrationJobResult.model_validate(prior)
                device, inode = capture.binding.identity
                recorded = await tx.connection.scalar(
                    select(workspaces.c.root_identity).where(
                        workspaces.c.id == saved.workspace_id,
                        workspaces.c.canonical_root == capture.binding.canonical,
                    )
                )
                if recorded == {"device": device, "inode": inode}:
                    await registrations.registered(tx, job_id, saved)


async def waiting_targets(tx: Transaction, job_id: str, source: str) -> list[RowMapping]:
    link, target, node = transitions.c, target_resolutions.c, plan_outcomes.c
    rows = await tx.connection.execute(
        select(target_resolutions, node.requirement_id, requirements.c.owner_item_id)
        .select_from(transitions)
        .join(target_resolutions, target.id == link.scope_id)
        .join(objectives, objectives.c.id == target.objective_id)
        .join(
            plan_outcomes,
            (node.objective_id == target.objective_id)
            & (node.input_revision == target.input_revision)
            & (node.proposal_index == target.proposal_index),
        )
        .join(requirements, requirements.c.id == node.requirement_id)
        .where(
            link.action == ACTION,
            link.cause_ref == job_id,
            link.objective_id == target.objective_id,
            link.input_revision == target.input_revision,
            target.version == link.expected_version,
            target.source_input_id == source,
            target.state == "needs_reference",
            target.work_item_id.is_(None),
            objectives.c.input_revision == target.input_revision,
            objectives.c.intent == "active",
            objectives.c.closure == "open",
            objectives.c.review_required.is_(False),
        )
        .order_by(target.proposal_index)
    )
    return list(rows.mappings())
