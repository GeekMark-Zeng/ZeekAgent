"""Project live workspace attestations and commit an explicit user decision against its source."""

from typing import Any

from sqlalchemy import Select, and_, func, insert, or_, select, tuple_
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql.selectable import Subquery

from zeekagent.domain import serialization
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_purpose import (
    HyperPurposeDecision,
    HyperPurposeDecisionReceipt,
    HyperPurposeEvidence,
    HyperPurposeSuggestion,
    HyperWorkspaceProfileReview,
)
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.resources import WorkspacePatch
from zeekagent.domain.serialization import canonical_json, content_digest, sha256_hex, utc_now
from zeekagent.domain.workspace_profile import RECENT_WORK_PERIOD
from zeekagent.modules.storage.api.workspace_profiles import edit_workspace
from zeekagent.modules.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.modules.storage.internal.persistence.hyperagent.directory_cursor import (
    DirectoryCursor,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.purpose_tables import (
    profile_checks,
    purpose_claims,
    purpose_decisions,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.report_sources import (
    current_report_sources,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import workspace_reports
from zeekagent.modules.storage.internal.persistence.resource_scope import require_workspace
from zeekagent.modules.storage.internal.persistence.transactions import (
    Database,
    Transaction,
    database_epoch,
)


async def record_purpose(
    conn: AsyncConnection,
    workspace: str,
    report: str,
    description: str,
    summary: str,
    location_epoch: int,
    revision: int,
) -> None:
    fact = sha256_hex([description, summary])
    semantic = sha256_hex([workspace, location_epoch, revision, fact])
    await conn.execute(
        insert(purpose_claims).values(
            report_id=report,
            workspace_id=workspace,
            location_epoch=location_epoch,
            purpose_revision=revision,
            suggestion_id="hpurpose_" + semantic,
            fact_digest=fact,
            description=description,
        )
    )


def live_claims(owner: RowMapping) -> Select[tuple[Any, ...]]:
    c, d, p = purpose_claims.c, purpose_decisions.c, workspace_reports.c
    later = workspace_reports.alias("later_report")
    claim = purpose_claims.alias("later_claim")
    replaced = (
        select(later.c.id)
        .select_from(later.outerjoin(claim, claim.c.report_id == later.c.id))
        .where(
            later.c.work_item_id == p.work_item_id,
            later.c.run_id == p.run_id,
            later.c.generation == p.generation,
            tuple_(later.c.created_at, later.c.id) > tuple_(p.created_at, p.id),
            or_(
                and_(claim.c.report_id.is_(None), p.kind == "result", later.c.kind == p.kind),
                claim.c.fact_digest != c.fact_digest,
            ),
        )
        .correlate(workspace_reports, purpose_claims)
        .exists()
    )
    return (
        current_report_sources()
        .join(purpose_claims, c.report_id == p.id)
        .outerjoin(purpose_decisions, d.suggestion_id == c.suggestion_id)
        .add_columns(
            p.id,
            p.version,
            p.content_digest.label("digest"),
            p.kind,
            p.summary,
            p.created_at.label("reported_at"),
            c.suggestion_id,
            c.description,
        )
        .where(
            c.workspace_id == owner.id,
            workspaces.c.id == c.workspace_id,
            c.location_epoch == owner.location_epoch,
            ~replaced,
        )
    )


def pending_claims(owner: RowMapping) -> Select[tuple[Any, ...]]:
    c, d = purpose_claims.c, purpose_decisions.c
    return live_claims(owner).where(
        c.purpose_revision == owner.purpose_revision,
        c.description != owner.description,
        d.suggestion_id.is_(None),
    )


def evidence(row: RowMapping) -> HyperPurposeEvidence:
    return HyperPurposeEvidence.model_validate(
        {k: row[k] for k in HyperPurposeEvidence.model_fields}
    )


def first_sources(records: Select[tuple[Any, ...]], field: str) -> Subquery:
    facts = records.subquery()
    ranked = select(
        facts,
        func.row_number()
        .over(partition_by=facts.c[field], order_by=(facts.c.reported_at, facts.c.id))
        .label("position"),
    ).subquery()
    return select(ranked).where(ranked.c.position == 1).subquery()


async def review_page(
    conn: AsyncConnection, workspace: str, limit: int, cursor: str | None
) -> HyperWorkspaceProfileReview:
    row = await require_workspace(conn, workspace, writable=True)
    scope = await DirectoryCursor.for_query(
        conn,
        "workspace_purpose",
        canonical_json([workspace, row.location_epoch, row.purpose_revision]),
    )
    after = scope.after(cursor)
    check = (
        (
            await conn.execute(
                select(profile_checks).where(
                    profile_checks.c.workspace_id == workspace,
                    profile_checks.c.location_epoch == row.location_epoch,
                    profile_checks.c.checked_at.is_not(None),
                )
            )
        )
        .mappings()
        .one_or_none()
    )
    result = HyperWorkspaceProfileReview(
        workspace_id=workspace,
        version=row.version,
        database_epoch=await database_epoch(conn),
        description=row.description,
        state="unverified",
        suggestions=[],
        checked_at=check.checked_at if check else None,
        checked_state=check.checked_state
        if check and check.checked_revision == row.purpose_revision and not check.checked_source_id
        else None,
    )
    c, d, p = purpose_claims.c, purpose_decisions.c, workspace_reports.c
    if not await conn.scalar(
        select(c.report_id)
        .where(c.workspace_id == workspace, c.location_epoch == row.location_epoch)
        .limit(1)
    ):
        return result
    confirmations = first_sources(
        live_claims(row)
        .add_columns(c.fact_digest)
        .where(
            c.description == row.description,
            (c.purpose_revision == row.purpose_revision)
            | ((d.applied_revision == row.purpose_revision) & (d.source_id == p.id)),
        ),
        "fact_digest",
    )
    verified = (
        (
            await conn.execute(
                select(confirmations)
                .order_by(confirmations.c.reported_at.desc(), confirmations.c.id.desc())
                .limit(1)
            )
        )
        .mappings()
        .first()
    )
    if verified:
        result.verified_source = evidence(verified)
        if (
            check
            and check.checked_revision == row.purpose_revision
            and check.checked_source_id == verified.id
        ):
            result.checked_state = check.checked_state
        cutoff = serialization.utc_now() - RECENT_WORK_PERIOD
        result.state = "verified" if result.verified_source.reported_at >= cutoff else "stale"
    pending = pending_claims(row)
    ranked = first_sources(pending, "suggestion_id")
    visible = (
        (
            await conn.execute(
                select(ranked)
                .where(
                    ranked.c.suggestion_id > after,
                )
                .order_by(ranked.c.suggestion_id)
                .limit(limit + 1)
            )
        )
        .mappings()
        .all()
    )
    result.suggestions = [
        HyperPurposeSuggestion(id=v.suggestion_id, description=v.description, source=evidence(v))
        for v in visible[:limit]
    ]
    if len(visible) > limit:
        result.next_cursor = scope.encode(visible[limit - 1].suggestion_id)
    if visible or after:
        alternatives = list(
            await conn.scalars(pending.with_only_columns(c.description).distinct().limit(2))
        )
        if alternatives:
            result.state = "conflicting" if len(alternatives) > 1 or verified else "review_needed"
    return result


def receipt(row: RowMapping) -> MutationResult:
    decision = HyperPurposeDecisionReceipt(
        workspace_id=row.workspace_id,
        suggestion_id=row.suggestion_id,
        decision=row.decision,
        version=row.workspace_version,
        source_id=row.source_id,
        decided_at=row.decided_at,
    )
    return MutationResult(
        status_code=200,
        body=decision.model_dump(mode="json"),
        headers={"ETag": f'"{decision.version}"'},
    )


async def decide(
    db: Database,
    workspace: str,
    suggestion: str,
    body: HyperPurposeDecision,
    key: str,
    version: int,
) -> MutationResult:
    async def save(tx: Transaction) -> MutationResult:
        conn, c, d, p = tx.connection, purpose_claims.c, purpose_decisions.c, workspace_reports.c
        owner = await require_workspace(conn, workspace, writable=True)
        prior = (
            (
                await conn.execute(
                    select(purpose_decisions).where(
                        d.suggestion_id == suggestion,
                        d.workspace_id == workspace,
                    )
                )
            )
            .mappings()
            .first()
        )
        if prior:
            if (
                prior.decision,
                prior.source_id,
                prior.source_version,
                prior.source_digest,
                prior.request_epoch,
                prior.request_version,
            ) == (
                body.decision,
                body.source_id,
                body.source_version,
                body.source_digest,
                body.database_epoch,
                version,
            ):
                return receipt(prior)
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "This suggestion already has a decision.", 409
            )
        if owner.version != version:
            raise ServiceError(ErrorCode.VERSION_CONFLICT, "The workspace profile changed.", 412)
        choice = (
            (
                await conn.execute(
                    pending_claims(owner).where(
                        c.suggestion_id == suggestion,
                        p.id == body.source_id,
                        p.version == body.source_version,
                        p.content_digest == body.source_digest,
                    )
                )
            )
            .mappings()
            .one_or_none()
        )
        if choice is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The purpose suggestion or its source changed.",
                409,
                details={"reason": "purpose_source_changed"},
            )
        next_version = version
        if body.decision == "accept":
            updated = await edit_workspace(
                tx, workspace, WorkspacePatch(description=choice.description), version
            )
            next_version = updated.version
        recorded = (
            (
                await conn.execute(
                    insert(purpose_decisions)
                    .values(
                        suggestion_id=suggestion,
                        workspace_id=workspace,
                        decision=body.decision,
                        request_epoch=body.database_epoch,
                        request_version=version,
                        workspace_version=next_version,
                        source_id=body.source_id,
                        source_version=body.source_version,
                        source_digest=body.source_digest,
                        applied_revision=owner.purpose_revision + 1
                        if body.decision == "accept"
                        else None,
                        decided_at=utc_now().isoformat(),
                    )
                    .returning(purpose_decisions)
                )
            )
            .mappings()
            .one()
        )
        await tx.append_event(
            EventDraft(
                type="configuration.changed",
                payload={
                    "resource_kind": "workspace_profile",
                    "resource_id": workspace,
                    "version": next_version,
                    "config_digest": content_digest(
                        [suggestion, body.decision, body.source_digest]
                    ),
                },
            )
        )
        return receipt(recorded)

    return await db.mutate(
        "POST",
        f"/api/v1/hyperagent/workspaces/{workspace}/profile/suggestions/{suggestion}/decide",
        key,
        body.model_dump(mode="json"),
        save,
        semantic_headers={"If-Match": f'"{version}"'},
        expected_database_epoch=body.database_epoch,
    )
