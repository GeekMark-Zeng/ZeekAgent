"""Schedule one evidence-bound coordinator decision after the workspace manifest is admissible."""

from typing import Any

from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.hyper_inquiries import HyperProgressSnapshot, HyperReportReference
from zeekagent.domain.hyper_reporting import HyperDeliveryReporting
from zeekagent.domain.hyper_synthesis import HyperSynthesis, SynthesisCitation
from zeekagent.domain.serialization import content_digest, utc_now
from zeekagent.modules.storage.internal.application.jobs import JobLease, JobService
from zeekagent.modules.storage.internal.persistence.hyperagent.delivery_reporting import (
    PREFIX,
    REPORTING,
    goal_reporting,
    original_factual_rollup,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.report_sources import (
    current_report_sources,
    newer_report_exists,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_admission import (
    restore_input_floor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.settled_assessment import (
    settled_assessment,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    source_model_routes,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inquiries,
    objectives,
    transitions,
    workspace_reports,
)
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.transactions import Transaction, database_epoch


async def published_results(
    conn: AsyncConnection,
    goal: str,
    manifest: dict[str, Any],
) -> list[HyperReportReference]:
    """Accept only an explicit result publication from each verified execution generation."""
    verified = [row for row in manifest["outcomes"] if row.get("run_id")]
    required = [row for row in verified if row.get("required", True)]
    runs = {entry["run_id"]: entry["generation"] for entry in required or verified}
    for contributor in manifest["supporting"]:
        runs.setdefault(contributor["run_id"], None)
    p = workspace_reports.c
    query = current_report_sources().add_columns(
        p.id, p.version, p.content_digest.label("digest"), p.kind
    )
    rows = (
        await conn.execute(
            query.where(
                p.objective_id == goal,
                p.kind == "result",
                p.run_id.in_(runs),
                ~newer_report_exists(),
            ).order_by(p.work_item_id, p.id)
        )
    ).mappings()
    refs = [
        HyperReportReference.model_validate({k: row[k] for k in HyperReportReference.model_fields})
        for row in rows
        if runs[row.run_id] is None or runs[row.run_id] == row.generation
    ]
    return refs if runs and {ref.run_id for ref in refs} == runs.keys() else []


async def review_key(
    conn: AsyncConnection,
    goal: str,
    epoch: str,
    manifest: dict[str, Any],
    requirements: list[str],
    refs: list[HyperReportReference],
    revision: int,
) -> str:
    from zeekagent.modules.storage.internal.persistence.hyperagent.completion import delivery_key

    # Context clearing can restart an in-flight decision. A verified delivery still refers
    # to the original plan and proofs; transient worker leases are fenced by active_review.
    payload = jobs.c.payload_json
    controls = (
        await conn.execute(
            select(
                payload["control_epoch"].as_integer(),
                payload["context_epoch"].as_integer(),
                transitions.c.input_revision,
            )
            .join_from(transitions, jobs, jobs.c.id == transitions.c.job_id)
            .where(
                transitions.c.objective_id == goal,
                transitions.c.action == "coordinate_input",
                transitions.c.input_revision == revision,
            )
        )
    ).one()
    return "hsynthesis_" + content_digest(
        [
            goal,
            epoch,
            delivery_key(manifest),
            [*requirements],
            list(controls),
            [[r.id, r.version, r.digest, r.task_id, r.run_id, r.generation] for r in refs],
        ]
    ).removeprefix("sha256:")


async def synthesis_state(
    conn: AsyncConnection,
    goal: str,
    manifest: dict[str, Any] | None,
    reporting: HyperDeliveryReporting | None,
    *,
    tx: Transaction | None = None,
) -> HyperSynthesis | None:
    if not reporting or not reporting.synthesis:
        return None
    result = HyperSynthesis(requirements=reporting.synthesis, status="awaiting_evidence")
    if not manifest:
        if assessment := await settled_assessment(conn, goal):
            result.status = "blocked"
            result.reason = "workspace_acceptance_incomplete"
            result.assessment_digest, result.workspace_assessments = assessment
        return result
    refs = await published_results(conn, goal, manifest)
    if not refs:
        result.reason = "missing_workspace_result"
        return result
    if (
        len(result.requirements) == 1
        and await original_factual_rollup(conn, goal) == result.requirements[0]
    ):
        # All required original outcomes and snapshot/process references were admitted by
        # workspace_manifest. Reproduce the versioned reports verbatim; infer no new facts.
        p = workspace_reports.c
        bodies = dict(
            (
                await conn.execute(
                    select(p.id, p.summary).where(
                        p.objective_id == goal, p.id.in_([ref.id for ref in refs])
                    )
                )
            ).all()
        )
        result.status = "verified"
        result.summary = (
            f"Formal acceptance is complete for {len(refs)} workspaces. "
            "The versioned workspace findings and verification evidence are attached below."
        )
        result.citations = [
            SynthesisCitation(source=ref, quote=bodies[ref.id], claim_numbers=[1]) for ref in refs
        ]
        return result
    epoch = await database_epoch(conn)
    controls = (
        await conn.execute(
            select(
                objectives.c.control_epoch,
                objectives.c.context_epoch,
                objectives.c.input_revision,
            ).where(objectives.c.id == goal)
        )
    ).one()
    identity = await review_key(
        conn, goal, epoch, manifest, result.requirements, refs, controls.input_revision
    )
    current = (
        await conn.execute(
            select(
                inquiries.c.status,
                inquiries.c.analysis,
                inquiries.c.reason,
                jobs.c.status.label("job_status"),
            )
            .outerjoin(jobs, jobs.c.id == inquiries.c.job_id)
            .where(inquiries.c.id == identity, inquiries.c.objective_id == goal)
        )
    ).first()
    if (
        current
        and current.status == "answered"
        and current.analysis
        and current.analysis.get("synthesis")
    ):
        from zeekagent.modules.storage.internal.persistence.hyperagent.inquiries import (
            inquiry_receipts,
        )

        checked = (await inquiry_receipts(conn, goal, [identity]))[identity]
        if checked.status == "answered":
            return HyperSynthesis.model_validate(current.analysis["synthesis"])
        result.status, result.reason = "blocked", checked.reason or "report_sources_changed"
        return result
    if (
        current
        and current.status == "queued"
        and current.job_status in {"failed", "cancelled", "recovery_required"}
    ):
        result.status, result.reason = "blocked", "coordination_interrupted"
        return result
    if current and current.status != "queued":
        result.status, result.reason = "blocked", current.reason
        return result
    result.status = "reviewing"
    if current or tx is None:
        return result
    revision = controls.input_revision
    t = transitions.c
    frozen = await conn.scalar(
        select(t.coordinator_binding_snapshot).where(
            t.objective_id == goal,
            t.action == "coordinate_input",
            t.input_revision == revision,
        )
    )
    if not frozen:
        result.status, result.reason = "blocked", "coordinator_unavailable"
        return result
    accepted = await JobService.enqueue_in_transaction(
        tx,
        "hyper_review",
        dict(
            review_id=identity,
            objective_id=goal,
            input_revision=revision,
            context_epoch=controls.context_epoch,
            control_epoch=controls.control_epoch,
            database_epoch=epoch,
            synthesis=True,
        ),
        recovery_policy="restart",
    )
    snapshot = HyperProgressSnapshot(
        captured_at=utc_now(),
        plan_revision=revision,
        intent="active",
        closure="open",
        review_required=False,
        unassigned_required=0,
        activities={},
    )
    await conn.execute(
        insert(inquiries).values(
            id=identity,
            objective_id=goal,
            kind="review",
            snapshot=snapshot.model_dump(mode="json"),
            status="queued",
            job_id=accepted.body["job_id"],
            model_snapshot=frozen,
            source_manifest=[r.model_dump(mode="json") for r in refs],
        )
    )
    tx.may_unblock_jobs = True
    return result


async def require_synthesis(
    conn: AsyncConnection,
    lease: JobLease,
    refs: list[HyperReportReference],
    route: tuple[str, str] | None = None,
) -> list[str]:
    from zeekagent.modules.storage.internal.persistence.hyperagent.completion import (
        workspace_manifest,
    )

    goal = str(lease.payload["objective_id"])
    report = await goal_reporting(conn, goal)
    manifest = await workspace_manifest(conn, goal)
    if (
        not manifest
        or not report
        or not report.synthesis
        or refs != await published_results(conn, goal, manifest)
        or await review_key(
            conn,
            goal,
            str(lease.payload["database_epoch"]),
            manifest,
            report.synthesis,
            refs,
            int(str(lease.payload["input_revision"])),
        )
        != lease.payload["review_id"]
    ):
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The accepted workspace evidence changed.",
            409,
            details={"reason": "report_sources_changed"},
        )
    if route:
        t = transitions.c
        records = await conn.execute(
            select(t.id, t.coordinator_binding_snapshot).where(
                t.scope_kind == REPORTING,
                t.scope_id == goal,
                t.objective_id == goal,
                t.action == REPORTING,
                t.status == "recorded",
                t.input_revision >= restore_input_floor(goal),
            )
        )
        for identity, record in records:
            if record["request"].get("synthesis"):
                permitted = await source_model_routes(
                    conn, "mandate:" + identity.removeprefix(PREFIX)
                )
                if permitted.get(route[0]) != route[1]:
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "The request does not permit this route.",
                        403,
                        details={"reason": "required_source_route_denied"},
                    )
    return report.synthesis
