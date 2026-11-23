"""Continue one reviewed task while its parent remains held."""

from collections.abc import Awaitable, Callable

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_planning import PlanView
from zeekagent.domain.hyper_restore import HyperRestoreDecision
from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.modules.contracts.api.coordinator_models import ModelLookup
from zeekagent.modules.storage.internal.persistence.conversation_tables import workspaces
from zeekagent.modules.storage.internal.persistence.hyperagent.directed_inputs import latest_input
from zeekagent.modules.storage.internal.persistence.hyperagent.planning import (
    PlanningJournal,
    frozen_model,
    include_saved_plan,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_admission import (
    ReviewedRoot,
    VerifyRoot,
    admission_roots,
    conflict,
    verify_review_roots,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.restore_task_scope import (
    CHOICE_PREFIX,
    CONTINUE_TASK,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.settings import selection
from zeekagent.modules.storage.internal.persistence.hyperagent.source_grants import (
    issue_source_mandate,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.source_inputs import record_source
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    plan_outcomes,
    requirements,
    target_resolutions,
    transitions,
    work_items,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.target_directory import (
    current_alias_cutoff,
    workspace_summaries,
)
from zeekagent.modules.storage.internal.persistence.transactions import Database, Transaction


async def continue_task(
    database: Database,
    planning: PlanningJournal | None,
    verify: VerifyRoot | None,
    get_receipt: Callable[[AsyncConnection, str], Awaitable[MutationResult]],
    goal: str,
    epoch: str,
    decision: HyperRestoreDecision,
    key: str,
    version: int,
    plan_view: PlanView = "full",
) -> MutationResult:
    task = decision.task_id
    assert task is not None
    lookup: ModelLookup
    checked: tuple[ReviewedRoot, ...]

    async def prepare() -> None:
        nonlocal lookup, checked
        checked = await verify_review_roots(database, goal, decision, version, verify)
        if planning is None:
            raise conflict("coordinator_unavailable")
        lookup = await planning.load_models()

    async def admit(tx: Transaction) -> MutationResult:
        conn = tx.connection
        if await admission_roots(conn, goal, decision, version) != checked:
            raise conflict("workspace_changed")
        config, config_version = await selection(conn)
        if not config.enabled:
            raise conflict("coordination_disabled")
        if not config.dispatch_enabled:
            raise conflict("dispatch_disabled")
        model = frozen_model(config, config_version, lookup)
        if await conn.scalar(
            select(inputs.c.id).where(
                inputs.c.objective_id == goal, inputs.c.client_request_id == key
            )
        ):
            raise ServiceError(
                ErrorCode.IDEMPOTENCY_CONFLICT, "This input identity is already in use.", 409
            )
        workspace = HyperWorkspaceSummary.model_validate(
            (
                await conn.execute(
                    workspace_summaries().where(workspaces.c.id == checked[0].workspace)
                )
            )
            .mappings()
            .one()
        )
        revision = (await conn.scalar(select(latest_input(goal, include_inquiries=True))) or 0) + 1
        goal_epoch = (
            await conn.execute(select(objectives.c.control_epoch).where(objectives.c.id == goal))
        ).scalar_one()
        now = utc_now().isoformat()
        source, requirement = new_id("hinput"), new_id("requirement")
        command = decision.remaining_instruction
        permission = decision.permission_level or "workspace_readonly"
        preferences = {"permission_level": permission}
        new_version = await tx.update_versioned(
            objectives,
            goal,
            version,
            {"updated_at": now, "requirements_revision": objectives.c.requirements_revision + 1},
        )
        await conn.execute(
            insert(inputs).values(
                id=source,
                objective_id=goal,
                work_item_id=task,
                client_request_id=key,
                request_epoch=epoch,
                accepted_version=new_version,
                input_revision=revision,
                issuer_kind="user",
                issuer_ref="local_user",
                text=command,
                content_digest=content_digest(command),
                execution_settings=preferences,
                alias_cutoff=current_alias_cutoff(),
                control_epoch=goal_epoch,
                delivery_state="proposed",
                created_at=now,
            )
        )
        await issue_source_mandate(
            conn,
            goal,
            source,
            task=task,
            routes=model.routes,
            permission=permission,
            control_epoch=goal_epoch,
            now=now,
        )
        await conn.execute(
            insert(requirements).values(
                id=requirement,
                objective_id=goal,
                source_input_id=source,
                input_revision=revision,
                expected_outcome=command,
                required=True,
                owner_item_id=task,
                participant_refs=[workspace.id],
                evidence_refs=[],
                created_at=now,
                updated_at=now,
            )
        )
        await conn.execute(
            insert(target_resolutions).values(
                id=new_id("htarget"),
                objective_id=goal,
                source_input_id=source,
                input_revision=revision,
                proposal_index=0,
                outcome=command,
                workspace_reference=workspace.id,
                state="registered",
                candidates=[],
                workspace=workspace.model_dump(mode="json"),
                basis="user_choice",
                work_item_id=task,
                created_at=now,
                updated_at=now,
            )
        )
        await conn.execute(
            insert(plan_outcomes).values(
                objective_id=goal,
                input_revision=revision,
                proposal_index=0,
                requirement_id=requirement,
            )
        )
        await record_source(conn, goal, source, revision, command, owner_index=0)
        await conn.execute(
            update(work_items)
            .where(work_items.c.id == task, work_items.c.objective_id == goal)
            .values(
                goal_ref=requirement,
                input_revision=revision,
                execution_settings=preferences,
                settings_revision=work_items.c.settings_revision + 1,
                control_epoch=work_items.c.control_epoch + 1,
                dispatch_state="ready",
                ready_since=now,
                updated_at=now,
                version=work_items.c.version + 1,
            )
        )
        await conn.execute(
            insert(transitions).values(
                id=f"{CHOICE_PREFIX}{epoch}:{task}",
                objective_id=goal,
                scope_kind="work_item",
                scope_id=task,
                cause_ref=decision.restore_id,
                expected_version=version,
                input_revision=revision,
                database_epoch=epoch,
                action=CONTINUE_TASK,
                status="accepted",
                coordinator_binding_snapshot={
                    "input_id": source,
                    "review_digest": decision.review_digest,
                    "workspace_id": workspace.id,
                    "permission_level": permission,
                },
                created_at=now,
                updated_at=now,
            )
        )
        await tx.append_event(
            EventDraft(
                type="hyper.input.changed",
                payload={
                    "objective_id": goal,
                    "input_id": source,
                    "input_revision": revision,
                    "version": new_version,
                },
            )
        )
        await tx.append_event(
            EventDraft(
                type="hyper.objective.changed",
                payload={"objective_id": goal, "version": new_version},
            )
        )
        tx.may_unblock_runs = tx.may_enable_managed_work = True
        return await get_receipt(conn, goal)

    return await database.mutate(
        "POST",
        f"/api/v1/hyperagent/objectives/{goal}/resume",
        key,
        {
            "database_epoch": epoch,
            "restore_review": decision.model_dump(mode="json"),
            **({"plan_view": plan_view} if plan_view != "full" else {}),
        },
        admit,
        semantic_headers={"If-Match": f'"{version}"'},
        expected_database_epoch=epoch,
        prepare=prepare,
        response_projection=include_saved_plan if plan_view == "full" else None,
    )
