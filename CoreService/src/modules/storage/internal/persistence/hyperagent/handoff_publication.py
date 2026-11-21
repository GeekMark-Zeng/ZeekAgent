"""Publish exact, host-confirmed outputs and release the matching dependency."""

from typing import Any

from sqlalchemy import and_, func, insert, literal, or_, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_tasks import HyperTaskDetail
from zeekagent.domain.runs import Run
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.modules.storage.internal.persistence.artifact_tables import artifacts
from zeekagent.modules.storage.internal.persistence.conversation_tables import sessions
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_tables import (
    consumptions,
    file_rules,
    granted_outputs,
    publication_sources,
    publications,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_changes import (
    record_replacement,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    dependencies,
    handoffs,
    inputs,
    mandates,
    objectives,
    plan_edges,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.operation_tables import (
    operations,
    retention_pins,
)
from zeekagent.modules.storage.internal.persistence.transactions import Transaction
from zeekagent.modules.storage.internal.persistence.working_copy_tables import file_snapshots


async def attach_publications(connection: AsyncConnection, objective: str, revision: int) -> bool:
    """Match only an unambiguous upstream task, recipient task and original user designation."""
    upstream, downstream = (
        work_items.alias("upstream_file_item"),
        work_items.alias("downstream_file_item"),
    )
    candidates = (
        select(
            file_rules.c.id.label("rule"),
            file_rules.c.version.label("rule_version"),
            plan_edges.c.dependency_id,
            dependencies.c.result_ref,
            dependencies.c.upstream_id,
            dependencies.c.downstream_id,
            dependencies.c.required_result,
            publications.c.id.label("publication"),
            publications.c.version,
            publications.c.artifact_id,
            publications.c.digest,
            assignments.c.mandate_revision,
        )
        .select_from(
            file_rules.join(inputs, inputs.c.id == file_rules.c.input_id)
            .join(
                plan_edges,
                and_(
                    plan_edges.c.objective_id == inputs.c.objective_id,
                    plan_edges.c.input_revision == inputs.c.input_revision,
                ),
            )
            .outerjoin(dependencies, dependencies.c.id == plan_edges.c.dependency_id)
            .outerjoin(upstream, upstream.c.id == dependencies.c.upstream_id)
            .outerjoin(downstream, downstream.c.id == dependencies.c.downstream_id)
            .outerjoin(
                publications,
                and_(
                    publications.c.work_item_id == upstream.c.id,
                    publications.c.input_revision == revision,
                    publications.c.path == file_rules.c.path,
                ),
            )
            .outerjoin(assignments, assignments.c.id == publications.c.assignment_id)
        )
        .where(
            file_rules.c.objective_id == objective,
            inputs.c.input_revision == revision,
            file_rules.c.status == "active",
            or_(
                file_rules.c.required_result.is_(None),
                file_rules.c.required_result == plan_edges.c.required_result,
            ),
            or_(
                plan_edges.c.dependency_id.is_(None),
                and_(
                    upstream.c.workspace_id == file_rules.c.producer_workspace_id,
                    downstream.c.workspace_id == file_rules.c.recipient_workspace_id,
                ),
            ),
        )
    )
    by_rule: dict[str, list[Any]] = {}
    for row in (await connection.execute(candidates)).mappings():
        by_rule.setdefault(row.rule, []).append(row)
    matching: dict[str, list[Any]] = {}
    for rows in by_rule.values():
        if len(rows) == 1 and rows[0].dependency_id:
            matching.setdefault(rows[0].dependency_id, []).append(rows[0])
    changed = False
    now = utc_now().isoformat()
    for edge, rows in matching.items():
        if len(rows) != 1:
            continue
        row = rows[0]
        if not row.publication or not row.mandate_revision:
            continue
        identifier = "hgrant_" + content_digest(
            [edge, row.rule, row.rule_version, row.publication, row.version, revision]
        ).removeprefix("sha256:")
        if row.result_ref == identifier:
            continue
        if await connection.scalar(select(handoffs.c.id).where(handoffs.c.id == identifier)):
            continue  # Replaying old events must never reactivate a revoked grant.
        if row.result_ref:
            replaced = await connection.scalar(
                update(handoffs)
                .where(handoffs.c.id == row.result_ref, handoffs.c.status == "active")
                .values(status="superseded", version=handoffs.c.version + 1, updated_at=now)
                .returning(handoffs.c.id)
            )
            if replaced:
                await record_replacement(connection, objective, revision, replaced, identifier, now)
        await connection.execute(
            insert(handoffs).values(
                id=identifier,
                dependency_id=edge,
                producer_item_id=row.upstream_id,
                recipient_item_id=row.downstream_id,
                artifact_ref=row.artifact_id,
                artifact_digest=row.digest,
                purpose=row.required_result,
                permitted_use=["read"],
                mandate_revision=row.mandate_revision,
                status="active",
                created_at=now,
                updated_at=now,
            )
        )
        await connection.execute(
            insert(granted_outputs).values(
                handoff_id=identifier,
                rule_id=row.rule,
                rule_version=row.rule_version,
                publication_id=row.publication,
                publication_version=row.version,
                input_revision=revision,
            )
        )
        await connection.execute(
            update(dependencies)
            .where(dependencies.c.id == edge)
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
    from zeekagent.modules.storage.internal.persistence.hyperagent.execution_report import (
        execution_report,
    )
    from zeekagent.modules.storage.internal.persistence.hyperagent.seats import unsettled_work
    from zeekagent.modules.storage.internal.persistence.hyperagent.task_queue import task_rows
    from zeekagent.modules.storage.internal.persistence.hyperagent.work_plan import (
        refresh_readiness,
    )
    from zeekagent.modules.storage.internal.persistence.run_access import read_run_model_routes
    from zeekagent.modules.storage.internal.persistence.run_tables import runs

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
                        file_rules.c.input_id == mandates.c.issuer_ref,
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
        signature = content_digest(
            [run.id, run.generation, report.delivery.model_dump(mode="json"), file, lineage]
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
            allowed_model_routes=routes,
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
        if lineage:
            await connection.execute(
                insert(publication_sources),
                [
                    dict(
                        publication_id=published.id,
                        publication_version=published.version,
                        handoff_id=reference,
                    )
                    for reference in lineage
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
    if await attach_publications(connection, task.objective_id, task.input_revision):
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
