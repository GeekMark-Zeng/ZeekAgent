"""Project the actual bound run separately from the user's intent and dispatch receipt."""

from sqlalchemy import and_, case, func, or_, select
from sqlalchemy.sql import ColumnElement, FromClause, Select

from zeekagent.domain.runs import TERMINAL_STATUSES
from zeekagent.modules.storage.internal.persistence.continuation_tables import run_continuations
from zeekagent.modules.storage.internal.persistence.conversation_tables import sessions, workspaces
from zeekagent.modules.storage.internal.persistence.hyperagent.copy_blockers import FAILED_COPY
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_task_scope import (
    task_requires_review,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.seats import (
    needs_resume_slot,
    unsettled_work,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    assignments,
    objectives,
    transitions,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.task_continuations import CONTINUE
from zeekagent.modules.storage.internal.persistence.job_tables import jobs
from zeekagent.modules.storage.internal.persistence.run_queue import native_claim_candidate
from zeekagent.modules.storage.internal.persistence.run_tables import runs
from zeekagent.modules.storage.internal.persistence.startup_recovery import pending_startup
from zeekagent.modules.storage.internal.persistence.working_copy_tables import working_copies

_queued_candidate = native_claim_candidate("queued")
_continuation_candidate = native_claim_candidate("continuation")


def with_execution(source: FromClause) -> FromClause:
    active = (
        select(assignments.c.id)
        .where(
            assignments.c.work_item_id == work_items.c.id,
            assignments.c.status == "active",
        )
        .correlate(work_items)
        .scalar_subquery()
    )
    held = (
        select(assignments.c.id)
        .where(
            assignments.c.work_item_id == work_items.c.id,
            assignments.c.status == "review_required",
        )
        .order_by(assignments.c.created_at.desc(), assignments.c.id.desc())
        .limit(1)
        .correlate(work_items)
        .scalar_subquery()
    )
    binding = case(
        (
            work_items.c.session_id.is_not(None),
            func.coalesce(
                active,
                case(
                    (
                        work_items.c.management_state == "detached",
                        select(assignments.c.id)
                        .where(
                            assignments.c.work_item_id == work_items.c.id,
                            assignments.c.status == "detached",
                        )
                        .order_by(assignments.c.created_at.desc(), assignments.c.id.desc())
                        .limit(1)
                        .correlate(work_items)
                        .scalar_subquery(),
                    ),
                    (objectives.c.review_required.is_(True), held),
                ),
            ),
        )
    )
    return (
        source.outerjoin(assignments, assignments.c.id == binding)
        .outerjoin(
            sessions,
            and_(
                sessions.c.id == work_items.c.session_id,
                sessions.c.workspace_id == work_items.c.workspace_id,
                sessions.c.deleted_at.is_(None),
                workspaces.c.deleted_at.is_(None),
            ),
        )
        .outerjoin(
            runs,
            and_(
                runs.c.id == assignments.c.run_id,
                runs.c.generation == assignments.c.generation,
                runs.c.session_id == sessions.c.id,
                func.json_extract(
                    runs.c.snapshot_json,
                    "$.development_id",
                    "$.config_digest",
                    "$.execution_limit.id",
                    "$.execution_limit.work_item_id",
                )
                == func.json_array(
                    work_items.c.development_id,
                    assignments.c.config_digest,
                    assignments.c.run_limit_ref,
                    work_items.c.id,
                ),
            ),
        )
    )


def dispatch_lease() -> ColumnElement[bool]:
    return (
        select(transitions.c.id)
        .where(
            transitions.c.scope_id == work_items.c.id,
            transitions.c.action == "dispatch",
            transitions.c.status == "leased",
        )
        .exists()
    )


def _bound_capacity_activity(continuation: Select[tuple[str]]) -> ColumnElement[str]:
    """Check the shared seat once for a bound run, then distinguish its native queue."""
    resume = continuation.exists()
    # User answers can be plain text. Only object signals carry an approval identity.
    signals = func.json_each(run_continuations.c.payload, "$.resume_values").table_valued(
        "type", "value"
    )
    signal = case((signals.c.type == "object", signals.c.value), else_="{}")
    approved = continuation.where(
        select(1)
        .select_from(signals)
        .where(
            func.json_extract(signal, "$.approval_id").is_not(None),
            func.json_extract(signal, "$.status") == "approved",
        )
        .correlate(run_continuations)
        .exists()
    )
    resume_reason = case(
        (and_(runs.c.status == "waiting_approval", approved.exists()), "approved_waiting_capacity"),
        else_="resume_waiting_capacity",
    )
    wait = case(
        (resume, case((_continuation_candidate, resume_reason))),
        (and_(runs.c.status == "queued", _queued_candidate), "waiting_capacity"),
    )
    return case((and_(or_(runs.c.status == "queued", resume), needs_resume_slot), wait))


def activity(
    dispatch_state: ColumnElement[str],
    *,
    full: bool = False,
    candidate: ColumnElement[bool] | None = None,
) -> ColumnElement[str]:
    status = runs.c.status
    stop = or_(objectives.c.intent == "stopped", work_items.c.intent == "stopped")
    settled_activity = case(
        {"succeeded": "execution_finished", "failed": "execution_failed"},
        value=status,
        else_="stopped",
    )
    leased = dispatch_lease()
    continuation = select(run_continuations.c.run_id).where(
        run_continuations.c.run_id == runs.c.id,
        run_continuations.c.status == "queued",
    )
    resume = continuation.exists()
    review_activity = (
        select(
            case(
                (jobs.c.status.in_(("queued", "running")), "verifying_checkpoint"),
                else_="review_required",
            )
        )
        .select_from(
            run_continuations.outerjoin(
                jobs,
                and_(
                    jobs.c.id == run_continuations.c.payload["approval_job_id"].as_string(),
                    jobs.c.run_id == run_continuations.c.run_id,
                    jobs.c.kind == "approval_continuation",
                ),
            )
        )
        .where(
            run_continuations.c.run_id == runs.c.id,
            run_continuations.c.status == "approval_pending",
            run_continuations.c.payload["generation"].as_integer() == runs.c.generation,
        )
        .correlate(runs)
        .scalar_subquery()
    )
    fresh_wait = (
        [(and_(dispatch_state == "ready", candidate), "waiting_capacity")]
        if candidate is not None
        else []
    )
    ordinary = case(
        *fresh_wait,
        (resume, "resume_queued"),
        (status == "waiting_approval", func.coalesce(review_activity, status)),
        (status == "paused", "run_paused"),
        (
            status == "queued",
            func.coalesce(
                select(
                    case(
                        (working_copies.c.status.in_(FAILED_COPY), "dispatch_blocked"),
                        (working_copies.c.status == "preparing", "preparing_workspace"),
                    )
                )
                .where(working_copies.c.id == sessions.c.working_copy_id)
                .correlate(sessions)
                .scalar_subquery(),
                "queued",
            ),
        ),
        (status.is_not(None), status),
        else_=dispatch_state,
    )
    return case(
        (work_items.c.management_state == "detached", "detached"),
        (workspaces.c.deleted_at.is_not(None), "workspace_unavailable"),
        (
            and_(work_items.c.session_id.is_not(None), sessions.c.id.is_(None)),
            "session_unavailable",
        ),
        (task_requires_review(), "review_required"),
        (
            and_(
                ~stop,
                work_items.c.dispatch_state == "awaiting_revalidation",
                (status == "queued") | status.in_(TERMINAL_STATUSES),
            ),
            "awaiting_revalidation",
        ),
        (and_(assignments.c.id.is_not(None), runs.c.id.is_(None)), "review_required"),
        (
            and_(
                ~stop,
                status.in_(("waiting_input", "waiting_approval", "recovery_required", "paused")),
                pending_startup(runs.c.id),
            ),
            "checking_startup",
        ),
        (and_(stop, status == "recovery_required"), "stopping"),
        (status == "recovery_required", "review_required"),
        (and_(stop, or_(status.not_in(TERMINAL_STATUSES), unsettled_work, leased)), "stopping"),
        (stop, settled_activity),
        (
            and_(
                status.in_(("failed", "cancelled", "paused")),
                select(transitions.c.id)
                .where(
                    transitions.c.scope_kind == "work_item",
                    transitions.c.scope_id == work_items.c.id,
                    transitions.c.action == CONTINUE,
                    transitions.c.status == "pending",
                )
                .exists(),
            ),
            "verifying_checkpoint",
        ),
        (
            and_(
                status.in_(("failed", "cancelled", "paused")),
                select(transitions.c.id)
                .where(
                    transitions.c.scope_kind == "work_item",
                    transitions.c.scope_id == work_items.c.id,
                    transitions.c.action == CONTINUE,
                    transitions.c.status == "held",
                )
                .exists(),
            ),
            "review_required",
        ),
        (status == "cancelling", "stopping"),
        (and_(status.in_(TERMINAL_STATUSES), unsettled_work), "review_required"),
        (status.in_(TERMINAL_STATUSES), settled_activity),
        (
            and_(dispatch_state == "ready", status.is_(None), leased),
            "preparing_workspace",
        ),
        else_=func.coalesce(_bound_capacity_activity(continuation), ordinary) if full else ordinary,
    )
