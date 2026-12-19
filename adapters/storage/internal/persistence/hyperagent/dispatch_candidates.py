"""Shared eligibility for selecting and explaining new workspace dispatches."""

from sqlalchemy import and_, case, func, or_, select, true
from sqlalchemy.sql import ColumnElement, FromClause

from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    workspace_binding_revision,
    workspaces,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_validity import (
    unmet_prerequisite,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_extensions import (
    source_in_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_membership import (
    execution_source,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.receiver_settings import (
    receiver_ceiling,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.restore_task_scope import (
    current_epoch,
    current_task_plan,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.session_destinations import is_busy
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import (
    activation_epoch,
    workspace_intake_paused,
    workspace_intake_revision,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    mandates,
    objectives,
    plan_edges,
    plan_outcomes,
    ready_for_dispatch,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.startup_recovery import workspace_reconciled

eligible = (
    select(
        work_items.c.id.label("item"),
        work_items.c.version,
        work_items.c.workspace_id,
        work_items.c.settings_revision,
        work_items.c.execution_settings,
        work_items.c.control_epoch.label("item_epoch"),
        objectives.c.id.label("objective"),
        objectives.c.control_epoch,
        work_items.c.input_revision,
        objectives.c.requirements_revision,
        objectives.c.context_epoch,
        workspace_binding_revision().label("workspace_version"),
        workspace_intake_revision(workspaces.c.id).label("intake_version"),
        activation_epoch().label("activation_epoch"),
        func.coalesce(
            target_resolutions.c.workspace["binding_revision"].as_integer(),
            target_resolutions.c.workspace["version"].as_integer(),
        ).label("chosen_version"),
        target_resolutions.c.outcome,
        target_resolutions.c.basis,
        target_resolutions.c.id.label("target_id"),
        inputs.c.id.label("source_id"),
        inputs.c.input_revision.label("source_revision"),
        inputs.c.text,
        inputs.c.content_digest,
        mandates.c.id.label("mandate"),
        mandates.c.version.label("mandate_version"),
        receiver_ceiling(work_items.c.id).label("permission_ceiling"),
        mandates.c.verification_strategy,
    )
    .select_from(
        work_items.join(objectives, objectives.c.id == work_items.c.objective_id)
        .join(workspaces, workspaces.c.id == work_items.c.workspace_id)
        .join(
            plan_outcomes,
            and_(
                plan_outcomes.c.objective_id == work_items.c.objective_id,
                plan_outcomes.c.input_revision == work_items.c.input_revision,
                plan_outcomes.c.requirement_id == work_items.c.goal_ref,
            ),
        )
        .join(
            target_resolutions,
            and_(
                target_resolutions.c.objective_id == plan_outcomes.c.objective_id,
                target_resolutions.c.input_revision == plan_outcomes.c.input_revision,
                target_resolutions.c.proposal_index == plan_outcomes.c.proposal_index,
                target_resolutions.c.work_item_id == work_items.c.id,
            ),
        )
        .join(inputs, inputs.c.id == execution_source(target_resolutions))
        .join(mandates, mandates.c.id == "mandate:" + inputs.c.id)
    )
    .where(
        ready_for_dispatch,
        ~unmet_prerequisite(plan_outcomes.alias(), plan_edges, work_items),
        objectives.c.intent == "active",
        objectives.c.closure == "open",
        current_task_plan(),
        workspaces.c.deleted_at.is_(None),
        workspaces.c.archived_at.is_(None),
        ~workspace_intake_paused(workspaces.c.id),
        target_resolutions.c.state == "registered",
        inputs.c.issuer_kind == "user",
        inputs.c.objective_id == objectives.c.id,
        source_in_plan(inputs, work_items.c.input_revision)
        | (
            (inputs.c.id != target_resolutions.c.source_input_id)
            & (inputs.c.request_epoch == current_epoch())
            & (inputs.c.input_revision < work_items.c.input_revision)
        ),
        case(
            (
                target_resolutions.c.basis == "existing_session",
                ~is_busy(target_resolutions.c.workspace_reference),
            ),
            else_=true(),
        ),
        mandates.c.objective_id == objectives.c.id,
        mandates.c.issuer_ref == inputs.c.id,
        mandates.c.status == "active",
        mandates.c.revocation_epoch == inputs.c.control_epoch,
    )
)
reserved = (
    select(transitions.c.id)
    .where(
        transitions.c.action == "dispatch",
        transitions.c.scope_id == work_items.c.id,
        transitions.c.input_revision == work_items.c.input_revision,
        or_(
            transitions.c.status != "released",
            and_(
                transitions.c.reason == "temporary_preparation_failure",
                func.julianday(transitions.c.updated_at) > func.julianday("now", "-1 second"),
            ),
        ),
    )
    .exists()
)

new_dispatch = eligible.where(~reserved, target_resolutions.c.basis.is_distinct_from("native_run"))


def ready_candidate(*, recovering: bool, owner: FromClause = work_items) -> ColumnElement[bool]:
    # Pin the inner statement to its own tables and probe by the visible outer item's primary key.
    candidates = new_dispatch.with_only_columns(work_items.c.id).correlate(None)
    if recovering:
        candidates = candidates.where(workspace_reconciled(work_items.c.workspace_id))
    ids = candidates.subquery("capacity_candidate")
    return select(ids.c.id).where(ids.c.id == owner.c.id).correlate(owner).exists()
