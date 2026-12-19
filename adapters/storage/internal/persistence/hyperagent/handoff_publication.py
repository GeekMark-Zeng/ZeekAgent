"""Publish exact, host-confirmed outputs and release the matching dependency."""

from typing import Any

from sqlalchemy import and_, func, insert, literal, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.adapters.storage.internal.persistence.conversation_tables import sessions
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_matching import (
    matching_publications,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_membership import (
    retained_for_item,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_routes import (
    restrict_routes,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import (
    consumptions,
    file_rules,
    granted_outputs,
    publication_sources,
    publications,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.publication_refresh import (
    refresh_authority,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.source_changes import (
    record_replacement,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    assignments,
    dependencies,
    handoffs,
    mandates,
    objectives,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import (
    operations,
    retention_pins,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Transaction
from zeekagent.adapters.storage.internal.persistence.working_copy_tables import file_snapshots
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_tasks import HyperTaskDetail
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest, new_id, utc_now


async def attach_publications(
    connection: AsyncConnection,
    objective: str,
    revision: int,
    *,
    producer_workspace: str | None = None,
) -> bool:
    """Issue one immutable grant for each unambiguous, authorized publication."""
    changed = False
    now = utc_now().isoformat()
    for rule, edge, output in await matching_publications(
        connection, objective, revision, producer_workspace
    ):
        identifier = "hgrant_" + content_digest(
            [edge.id, rule.id, rule.version, output.id, output.version, revision]
        ).removeprefix("sha256:")
        if rule.bound == edge.id and (
            edge.issued_rule,
            edge.issued_rule_version,
            edge.issued_file,
            edge.issued_version,
        ) == (rule.id, rule.version, output.id, output.version):
            # Native reads already reference this immutable handoff.
            continue
        if edge.result_ref == identifier:
            continue
        if await connection.scalar(select(handoffs.c.id).where(handoffs.c.id == identifier)):
            continue  # Replaying old events must never reactivate a revoked grant.
        if edge.result_ref:
            replaced = await connection.scalar(
                update(handoffs)
                .where(handoffs.c.id == edge.result_ref, handoffs.c.status == "active")
                .values(status="superseded", version=handoffs.c.version + 1, updated_at=now)
                .returning(handoffs.c.id)
            )
            if replaced:
                await record_replacement(connection, objective, revision, replaced, identifier, now)
        await connection.execute(
            insert(handoffs).values(
                id=identifier,
                dependency_id=edge.id,
                producer_item_id=edge.upstream_id,
                recipient_item_id=edge.downstream_id,
                artifact_ref=output.artifact_id,
                artifact_digest=output.digest,
                purpose=edge.required_result,
                permitted_use=["read"],
                mandate_revision=output.mandate_revision,
                status="active",
                created_at=now,
                updated_at=now,
            )
        )
        await connection.execute(
            insert(granted_outputs).values(
                handoff_id=identifier,
                rule_id=rule.id,
                rule_version=rule.version,
                publication_id=output.id,
                publication_version=output.version,
                input_revision=revision,
            )
        )
        await connection.execute(
            update(dependencies)
            .where(dependencies.c.id == edge.id)
            .values(
                result_ref=identifier,
                status="available",
                version=dependencies.c.version + 1,
                updated_at=now,
            )
        )
        changed = True
    return changed


async def confirmed_file(
    connection: AsyncConnection, run: Run, task: HyperTaskDetail, file: dict[str, Any]
) -> bool:
    action = operations.c.snapshot_json["normalized_action"]
    changes = func.json_each(
        operations.c.snapshot_json, "$.normalized_action.changes"
    ).table_valued("value")
    changed_path = (
        select(literal(1))
        .select_from(changes)
        .where(
            func.json_extract(changes.c.value, "$.path") == file["path"],
            func.json_extract(changes.c.value, "$.after_state.kind") == "file",
            func.json_extract(changes.c.value, "$.after_state.digest") == file["after_hash"],
        )
        .correlate(operations)
        .exists()
    )
    op = (
        select(operations.c.id)
        .join(sessions, sessions.c.id == run.session_id)
        .where(
            operations.c.run_id == run.id,
            operations.c.status == "succeeded",
            operations.c.snapshot_json["generation"].as_integer() == run.generation,
            operations.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
            == sessions.c.working_copy_id,
            action["after_snapshot_id"].as_string() == file["after_snapshot_id"],
            changed_path,
            action["task_candidate"].as_boolean().is_not(True),
            action["kind"].as_string().is_distinct_from("external_file"),
        )
        .exists()
    )
    origin = artifacts.c.snapshot_json["origin"]
    return bool(
        await connection.scalar(
            select(artifacts.c.id)
            .join(file_snapshots, file_snapshots.c.id == origin["snapshot_id"].as_string())
            .where(
                artifacts.c.id == file["after_artifact_id"],
                artifacts.c.snapshot_json["digest"].as_string() == file["after_hash"],
                artifacts.c.snapshot_json["status"].as_string() == "ready",
                file_snapshots.c.workspace_id == task.workspace_id,
                file_snapshots.c.id == file["after_snapshot_id"],
                origin["kind"].as_string() == "snapshot",
                origin["snapshot_role"].as_string() == "file",
                op,
            )
        )
    )


async def publish_outputs(tx: Transaction, run: Run) -> None:
    from zeekagent.adapters.storage.internal.persistence.hyperagent.execution_report import (
        execution_report,
    )
    from zeekagent.adapters.storage.internal.persistence.hyperagent.seats import unsettled_work
    from zeekagent.adapters.storage.internal.persistence.hyperagent.task_queue import task_rows
    from zeekagent.adapters.storage.internal.persistence.hyperagent.work_plan import (
        refresh_readiness,
    )
    from zeekagent.adapters.storage.internal.persistence.run_access import read_run_model_routes
    from zeekagent.adapters.storage.internal.persistence.run_tables import runs

    limit = run.execution_limit
    if limit is None or run.status != "succeeded":
        return
    connection = tx.connection
    selected = (
        await connection.execute(
            select(file_rules.c.id, file_rules.c.path, assignments.c.id.label("assignment"))
            .select_from(
                work_items.join(assignments, assignments.c.work_item_id == work_items.c.id)
                .join(objectives, objectives.c.id == work_items.c.objective_id)
                .join(mandates, mandates.c.id == limit.mandate_id)
                .join(
                    file_rules,
                    and_(
                        file_rules.c.objective_id == work_items.c.objective_id,
                        file_rules.c.producer_workspace_id == work_items.c.workspace_id,
                        (file_rules.c.input_id == mandates.c.issuer_ref)
                        | retained_for_item(
                            work_items.c.input_revision, work_items.c.id, producer_only=True
                        ),
                    ),
                )
            )
            .where(
                work_items.c.id == limit.work_item_id,
                work_items.c.session_id == run.session_id,
                work_items.c.management_state == "managed",
                work_items.c.intent == "active",
                work_items.c.input_revision == objectives.c.input_revision,
                objectives.c.intent == "active",
                objectives.c.review_required.is_(False),
                assignments.c.status == "active",
                assignments.c.run_id == run.id,
                assignments.c.generation == run.generation,
                assignments.c.run_limit_ref == limit.id,
                assignments.c.config_digest == run.config_digest,
                mandates.c.status == "active",
                mandates.c.version == limit.mandate_revision,
                file_rules.c.status == "active",
            )
        )
    ).all()
    if not selected:
        return
    phase = next(
        (
            p
            for p in reversed(run.phases)
            if p.phase == "response" and p.generation == run.generation
        ),
        None,
    )
    if not phase or phase.status != "completed":
        return
    receipt = phase.details.get("delivery")
    files = receipt.get("files") if isinstance(receipt, dict) else None
    if not isinstance(files, list):
        return
    row = (
        (
            await connection.execute(
                task_rows(details=True).where(work_items.c.id == limit.work_item_id)
            )
        )
        .mappings()
        .one()
    )
    task = HyperTaskDetail.model_validate(row)
    report = await execution_report(connection, task)
    if (
        not report
        or not report.delivery
        or report.delivery.user_ended is not False
        or report.delivery.verification_status != "completed"
        or any(check.required and check.status != "passed" for check in report.checks)
        or await connection.scalar(select(runs.c.id).where(runs.c.id == run.id, unsettled_work))
    ):
        return
    designated: dict[str, list[str]] = {}
    for record in selected:
        designated.setdefault(record.path, []).append(record.id)
    read_ids = select(consumptions.c.handoff_id).where(
        consumptions.c.run_id == run.id, consumptions.c.generation == run.generation
    )
    # Flatten the immutable upstream manifest once at publication. Subsequent admission
    # checks can compare every actual source directly, without recursively walking the graph.
    ancestors = read_ids.union(
        select(publication_sources.c.handoff_id)
        .join(
            granted_outputs,
            and_(
                granted_outputs.c.publication_id == publication_sources.c.publication_id,
                granted_outputs.c.publication_version == publication_sources.c.publication_version,
            ),
        )
        .where(granted_outputs.c.handoff_id.in_(read_ids))
    )
    lineage = sorted(await connection.scalars(ancestors))
    routes = await read_run_model_routes(connection, run.session_id, run.id)
    if not routes:
        return
    now = utc_now().isoformat()
    changed = False
    confirmed: list[tuple[dict[str, Any], list[str], dict[str, str]]] = []
    for file in files:
        if (
            not isinstance(file, dict)
            or not isinstance(file.get("path"), str)
            or file["path"] not in designated
            or file.get("continuous") is not True
            or file.get("kind") not in {"add", "modify"}
            or not all(
                isinstance(file.get(k), str)
                for k in ("after_artifact_id", "after_hash", "after_snapshot_id")
            )
            or not await confirmed_file(connection, run, task, file)
        ):
            continue
        confirmed.append((file, lineage, routes))
    refreshed = receipt.get("revalidated_handoffs", []) if isinstance(receipt, dict) else []
    if isinstance(refreshed, list) and refreshed:
        from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
            stale_execution_input,
            unmet_prerequisite,
        )
        from zeekagent.adapters.storage.internal.persistence.hyperagent.prerequisite_reads import (
            unread_inputs,
        )
        from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
            plan_edges,
            plan_outcomes,
        )

        adopted = await connection.scalar(
            select(work_items.c.id)
            .join(runs, runs.c.session_id == work_items.c.session_id)
            .where(
                work_items.c.id == task.id,
                runs.c.id == run.id,
                runs.c.generation == run.generation,
                ~unread_inputs(),
                ~unmet_prerequisite(plan_outcomes, plan_edges, work_items),
                ~stale_execution_input(),
            )
        )
        if adopted:
            for proof in refreshed:
                if not isinstance(proof, dict) or proof.get("path") not in designated:
                    continue
                prior = await refresh_authority(
                    connection, run, proof, report.verification_snapshot_id
                )
                if prior:
                    allowed = restrict_routes(routes, prior[0])
                    if allowed:
                        confirmed.append((proof, sorted(set(lineage) | prior[1]), allowed))
    for file, sources, allowed in confirmed:
        signature = content_digest(
            [run.id, run.generation, report.delivery.model_dump(mode="json"), file, [*sources]]
        )
        value = dict(
            work_item_id=task.id,
            path=file["path"],
            assignment_id=selected[0].assignment,
            run_id=run.id,
            generation=run.generation,
            input_revision=task.input_revision,
            artifact_id=file["after_artifact_id"],
            digest=file["after_hash"],
            snapshot_id=file["after_snapshot_id"],
            receipt_digest=signature,
            allowed_model_routes=allowed,
            updated_at=now,
        )
        published = (
            await connection.execute(
                sqlite_insert(publications)
                .values(**value, id=new_id("hpublication"), created_at=now)
                .on_conflict_do_update(
                    index_elements=[publications.c.work_item_id, publications.c.path],
                    set_={**value, "version": publications.c.version + 1},
                    where=publications.c.receipt_digest != signature,
                )
                .returning(publications.c.id, publications.c.version)
            )
        ).first()
        if not published:
            continue
        changed = True
        if sources:
            await connection.execute(
                insert(publication_sources),
                [
                    dict(
                        publication_id=published.id,
                        publication_version=published.version,
                        handoff_id=reference,
                    )
                    for reference in sources
                ],
            )
        await connection.execute(
            sqlite_insert(retention_pins).on_conflict_do_nothing(),
            [
                dict(
                    target_kind=kind,
                    target_id=identifier,
                    owner_kind="hyper_file_rule",
                    owner_id=rule_id,
                    reason="file_delivery",
                )
                for rule_id in designated[str(file["path"])]
                for kind, identifier in (
                    ("artifact", value["artifact_id"]),
                    ("snapshot", value["snapshot_id"]),
                )
            ],
        )
    if changed and await attach_publications(
        connection, task.objective_id, task.input_revision, producer_workspace=task.workspace_id
    ):
        await refresh_readiness(connection, task.objective_id, task.input_revision)
        version = await connection.scalar(
            update(objectives)
            .where(objectives.c.id == task.objective_id)
            .values(version=objectives.c.version + 1, updated_at=now)
            .returning(objectives.c.version)
        )
        await tx.append_event(
            EventDraft(
                type="hyper.objective.changed",
                payload={"objective_id": task.objective_id, "version": version},
            )
        )
        tx.may_unblock_runs = True
        tx.may_enable_managed_work = True
