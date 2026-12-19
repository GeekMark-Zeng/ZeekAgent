"""Durable workspace placement for model outcomes, separate from project execution admission."""

from __future__ import annotations

from functools import lru_cache
from typing import Any

from sqlalchemy import Integer, Select, String, bindparam, case, cast, func, insert, select, update
from sqlalchemy.engine import RowMapping
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.hyperagent import (
    adoptions,
    native_bindings,
    original_tasks,
    plan_extensions,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.directory import DirectoryCursor
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_rules import (
    designated_files,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.notice_events import (
    publish_subject,
    subject_changed,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.placement_rows import (
    PLACEMENT_BATCH,
    PlacementRows,
    placement_id,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.plan_membership import (
    QUEUED_PREFIX,
    QUEUED_SOURCE,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.previous_placements import (
    PriorPlacement,
    previous_workspaces,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.profile_maintenance import (
    check_on_lookup,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.project_directories import (
    waiting_targets,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.receiver_settings import (
    bind_receiver_settings,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import require_activation
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    inputs,
    objectives,
    plan_outcomes,
    requirements,
    source_spans,
    transitions,
    work_items,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    target_resolutions as targets,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.target_directory import (
    MAX_OFFERED,
    alias_still_confirmed,
    exact_candidates,
    live_candidates,
    lookup,
    planning_hints,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.work_plan import (
    UNSTARTED,
    AvailableRequirements,
    bind_dependencies,
    create_requirement,
    publish_edges,
    refresh_readiness,
    requirement_for,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Database, Transaction
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.hyper_native_reference import NativeRecipients, NativeReference
from zeekagent.domain.hyper_optional import split_optional_ranges
from zeekagent.domain.hyper_planning import HyperPlan
from zeekagent.domain.hyper_source_text import addressed_ranges
from zeekagent.domain.hyper_target_exclusions import explicitly_excluded, workspace_exclusions
from zeekagent.domain.hyper_targets import (
    HyperAdoptionPage,
    HyperTargetAnswer,
    HyperTargetLookup,
    HyperTargetPage,
    HyperTargetResolution,
    HyperTaskAdoption,
    TargetBasis,
)
from zeekagent.domain.hyper_task_selection import resumed_proposals
from zeekagent.domain.hyper_workspace_registration import (
    DirectoryInspection,
    WorkspaceRegistrationJobResult,
)
from zeekagent.domain.hyperagent import HyperWorkspaceSummary
from zeekagent.domain.mutations import MutationResult
from zeekagent.domain.serialization import canonical_json, utc_now
from zeekagent.ports.api.target_selection import TargetSelection


def missing() -> ServiceError:
    return ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Workspace resolution not found.", 404)


def detail(row: RowMapping) -> HyperTargetResolution:
    return HyperTargetResolution.model_validate(
        {
            **{k: row[k] for k in HyperTargetResolution.model_fields if k in row},
            "existing_task_required": row["state"] == "needs_choice" and bool(row["workspace"]),
        }
    )


def choice_receipt(row: HyperTargetResolution) -> MutationResult:
    return MutationResult(
        status_code=200, body=row.model_dump(mode="json"), headers={"ETag": f'"{row.version}"'}
    )


async def store_outcome(
    tx: Transaction, row: HyperTargetResolution, requirement: str, now: str
) -> None:
    rows = PlacementRows(row.objective_id, {}, row.input_revision, now)
    rows.add_outcome(row, requirement)
    await rows.flush(tx)


@lru_cache(maxsize=8)
def target_page_query(
    specific_resolution: bool, specific_source: bool, after: bool
) -> Select[tuple[Any, ...]]:
    t, receipt = targets.c, transitions.c
    received = (
        select(receipt.id)
        .where(
            receipt.id == "dispatch:" + t.work_item_id + ":" + cast(t.input_revision, String),
            receipt.scope_id == t.work_item_id,
            receipt.objective_id == t.objective_id,
            receipt.cause_ref == t.source_input_id,
            receipt.action == "dispatch",
            receipt.status == "accepted",
        )
        .exists()
    )
    adoption = (
        select(receipt.scope_id)
        .where(
            receipt.id == adoptions.PREFIX + t.work_item_id,
            receipt.action == adoptions.ADOPT,
        )
        .scalar_subquery()
    )
    stmt = select(
        targets,
        plan_extensions.added_at(targets).label("source_input_revision"),
        received.label("instruction_received"),
        adoption.label("adoption_run_id"),
        case(
            (
                t.basis.in_(("native_task", "native_run", "existing_session")),
                native_bindings.original_reference(),
            )
        ).label("original_execution_ref"),
    ).where(t.objective_id == bindparam("goal"), t.input_revision == bindparam("revision"))
    if specific_resolution:
        stmt = stmt.where(t.id == bindparam("resolution"))
    if specific_source:
        stmt = stmt.where(t.source_input_id == bindparam("source"))
    if after:
        stmt = stmt.where(t.proposal_index > bindparam("after"))
    return stmt.order_by(t.proposal_index).limit(bindparam("page_size", type_=Integer))


class TargetJournal:
    def __init__(self, database: Database, policy: TargetSelection) -> None:
        self.database = database
        self.policy = policy

    async def adoption_candidates(
        self, workspace: str | None, limit: int, cursor: str | None, resolution: str | None = None
    ) -> HyperAdoptionPage:
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            return await adoptions.page(conn, workspace, limit, cursor, resolution)

    async def page(
        self,
        objective_id: str,
        revision: int | None,
        limit: int,
        cursor: str | None,
        resolution_id: str | None = None,
    ) -> HyperTargetPage:
        async with self.database.engine.connect() as connection:
            await connection.exec_driver_sql("BEGIN")
            latest = await connection.scalar(
                select(objectives.c.input_revision).where(objectives.c.id == objective_id)
            )
            if latest is None:
                raise missing()
            selected = revision or latest
            source_id = None
            if revision is not None:
                source = (
                    await connection.execute(
                        select(
                            inputs.c.id, plan_extensions.extension_plan(inputs).label("plan")
                        ).where(
                            inputs.c.objective_id == objective_id,
                            inputs.c.issuer_kind == "user",
                            inputs.c.input_revision == revision,
                        )
                    )
                ).first()
                if source is not None:
                    selected = source.plan or revision
                    if source.plan is not None or resolution_id is None:
                        source_id = source.id
            scope = await DirectoryCursor.for_query(
                connection,
                "target_resolutions",
                canonical_json([objective_id, selected, source_id, resolution_id]),
            )
            query = target_page_query(
                resolution_id is not None, source_id is not None, bool(cursor)
            )
            values = dict(
                goal=objective_id,
                revision=selected,
                source=source_id,
                resolution=resolution_id,
                after=int(scope.after(cursor)) if cursor else None,
                page_size=limit + 1,
            )
            rows = (await connection.execute(query, values)).mappings().all()
        return HyperTargetPage(
            items=[detail(row) for row in rows[:limit]],
            next_cursor=scope.encode(str(rows[limit - 1]["proposal_index"]))
            if len(rows) > limit
            else None,
        )

    async def prepare_hints(
        self, plan: HyperPlan, message: str
    ) -> dict[str, list[HyperWorkspaceSummary]]:
        exclusions = workspace_exclusions(message)
        references = {(p.workspace_reference or "").strip() for p in plan.proposals}
        mentioned = {
            ref
            for ref in references
            if ref
            and not explicitly_excluded(exclusions, ref)
            and self.policy.mentioned(ref, message, identity=False)
        }
        async with self.database.engine.connect() as conn:
            await conn.exec_driver_sql("BEGIN")
            hints = await planning_hints(conn, mentioned)
        for reference, matches in hints.items():
            await check_on_lookup(self.database, reference, matches)
        return hints

    async def from_plan(
        self,
        tx: Transaction,
        decision: RowMapping,
        plan: HyperPlan,
        hints: dict[str, list[HyperWorkspaceSummary]],
        project_directories: dict[str, DirectoryInspection],
        native: NativeRecipients,
    ) -> tuple[bool, dict[int, PriorPlacement]]:
        source = (
            (
                await tx.connection.execute(
                    select(inputs).where(inputs.c.id == decision["cause_ref"])
                )
            )
            .mappings()
            .one()
        )
        exclusions = workspace_exclusions(source["text"])
        continuations = resumed_proposals(
            source["text"],
            source["input_revision"],
            plan,
            lambda ref, clause: self.policy.mentioned(ref, clause, identity=True, alias=True),
        )
        inherited = (
            await original_tasks.unassigned(tx.connection, source["objective_id"], self.policy)
            if source["input_revision"] > 1
            else set()
        )
        cache: dict[
            str,
            tuple[list[HyperWorkspaceSummary], tuple[HyperWorkspaceSummary, TargetBasis] | None],
        ] = {}
        now = utc_now().isoformat()
        if plan.dependencies is None:
            raise ValueError("An admitted plan must declare its prerequisites.")
        if len(plan.proposals) >= PLACEMENT_BATCH:
            await tx.prepare_bulk_write()
        pending_items: list[str] | None = None
        if (
            source["input_revision"] == 1
            and len(plan.proposals) >= PLACEMENT_BATCH
            and not (native.by_index or native.pending)
            and not await tx.connection.scalar(
                select(plan_outcomes.c.requirement_id)
                .where(plan_outcomes.c.objective_id == source["objective_id"])
                .limit(1)
            )
        ):
            pending_items = []
        previous = await previous_workspaces(tx.connection, source, plan, self.policy)
        writes = PlacementRows(
            source["objective_id"],
            source["execution_settings"] or {},
            source["input_revision"],
            now,
            dependents={edge.downstream_index for edge in plan.dependencies},
        )
        available = await AvailableRequirements.load(
            tx.connection,
            source["objective_id"],
            source["input_revision"],
            writes.settings,
            {proposal.outcome for proposal in plan.proposals},
            {placement.item for placement in previous.values()},
        )
        retained: dict[int, PriorPlacement] = {}
        queued = []
        requirement_ids = []
        designated = {
            rule[key]
            for rule in await designated_files(tx.connection, source["id"])
            for key in ("producer_workspace_id", "recipient_workspace_id")
        }
        references = {
            proposal.workspace_reference.strip()
            for index, proposal in enumerate(plan.proposals)
            if proposal.workspace_reference
            and index not in native.by_index
            and index not in native.pending
        }
        directory = await exact_candidates(
            tx.connection,
            {
                reference
                for reference in references
                if reference
                and reference not in project_directories
                and not explicitly_excluded(exclusions, reference)
                and (
                    reference in designated
                    or self.policy.mentioned(reference, source["text"], identity=False)
                )
            },
        )
        for index, proposal in enumerate(plan.proposals):
            pin = native.by_index.get(index)
            pending = native.pending.get(index)
            carry = pending if pending and (not pin or pending.pin.new_session_task) else None
            bound = carry.pin if carry else pin
            reference = bound.reference if bound else (proposal.workspace_reference or "").strip()
            if reference not in cache:
                offered: list[HyperWorkspaceSummary] = []
                if not bound and reference in directory:
                    offered = directory[reference]
                    if len(offered) > MAX_OFFERED:
                        offered = []
                    elif not offered and (proposed := hints.get(reference)):
                        # Recheck only the bounded suggestions; fuzzy directory scans use a reader.
                        offered = await live_candidates(tx.connection, proposed)
                selection = self.policy.exact(reference, offered)
                if exclusions:
                    offered = [
                        w
                        for w in offered
                        if not explicitly_excluded(
                            exclusions, w.id, w.root_path, w.name, *w.aliases
                        )
                    ]
                    if selection and selection[0] not in offered:
                        selection = None
                if (
                    selection
                    and selection[1] == "alias"
                    and not await alias_still_confirmed(
                        tx.connection, selection[0].id, reference, source["alias_cutoff"]
                    )
                ):
                    selection = None
                if (
                    selection
                    and reference not in designated
                    and not self.policy.mentioned(
                        reference, source["text"], identity=True, alias=selection[1] == "alias"
                    )
                ):
                    offered, selection = [], None
                cache[reference] = offered, selection
            offered, selection = cache[reference]
            prior_placement = (
                previous.get(index) if not bound and index not in continuations else None
            )
            if prior_placement and prior_placement.needs_confirmation:
                if selection and selection[0].id == prior_placement.workspace.id:
                    offered, selection = [], None
                prior_placement = None
            if prior_placement and (offered or selection):
                if not selection or selection[0].id != prior_placement.workspace.id:
                    prior_placement = None
            elif prior_placement:
                workspace = prior_placement.workspace
                offered, selection = [workspace], (workspace, "binding")
            if pending:
                requirement_id, prior_owner = pending.requirement, pending.prior_owner
            elif pin and pin.new_session_task:
                requirement_id, prior_owner = (
                    writes.new_requirement(source["id"], proposal.outcome),
                    None,
                )
            elif (
                prior_placement
                and (prior_placement.native or prior_placement.keep_queued_source)
                and prior_placement.requirement not in inherited
            ):
                requirement_id, prior_owner = prior_placement.requirement, prior_placement.item
            else:
                reused = available.take(
                    proposal.outcome,
                    reference or None,
                    selection[0] if selection and index not in continuations else None,
                    prior_placement.item if prior_placement else None,
                )
                requirement_id, prior_owner = reused or (
                    writes.new_requirement(source["id"], proposal.outcome),
                    None,
                )
            placement = selection if not bound else None
            require_original = placement is not None and (
                index in continuations or requirement_id in inherited
            )
            item = (
                writes.work_item(index, placement[0].id, requirement_id, prior_owner)
                if placement and not require_original
                else None
            )
            row = HyperTargetResolution(
                id=placement_id("htarget"),
                version=1,
                objective_id=source["objective_id"],
                source_input_id=source["id"],
                input_revision=source["input_revision"],
                proposal_index=index,
                outcome=proposal.outcome,
                workspace_reference=reference or None,
                state="registered"
                if item
                else "needs_choice"
                if offered or require_original
                else "needs_reference",
                candidates=[] if require_original else offered,
                workspace=placement[0] if placement else None,
                basis=placement[1] if placement else None,
                work_item_id=item,
                existing_task_required=require_original,
                answer_text=None,
            )
            requirement_ids.append(requirement_id)
            if (
                (pin or index in continuations)
                and not (bound and bound.new_session_task)
                and requirement_id not in inherited
            ):
                await original_tasks.record(tx.connection, requirement_id, decision, now)
            if bound:
                # Native adoption verifies the actual task against materialized responsibilities.
                await writes.flush(tx)
                pin_id = (
                    carry.capture if carry else native_bindings.input_key(source["id"], reference)
                )
                await self.place_native(
                    tx,
                    row,
                    source,
                    decision["database_epoch"],
                    requirement_id,
                    bound,
                    reconsider=pin is not None,
                    prior_owner=prior_owner,
                )
                await native_bindings.bind(
                    tx.connection, row, pin_id, decision["database_epoch"], now
                )
            writes.add_outcome(row, requirement_id)
            if pending_items is not None and row.work_item_id:
                if prior_owner:
                    pending_items = None
                elif writes.dependents is not None and index in writes.dependents:
                    pending_items.append(row.work_item_id)
            if len(writes.nodes) >= PLACEMENT_BATCH:
                await writes.flush(tx)
            available.record(requirement_id, row.work_item_id)
            if prior_placement and row.work_item_id == prior_placement.item:
                retained[index] = prior_placement
                if prior_placement.keep_queued_source:
                    queued.append(
                        dict(
                            id=QUEUED_PREFIX + row.id,
                            objective_id=row.objective_id,
                            scope_kind="work_item",
                            scope_id=row.work_item_id,
                            cause_ref=prior_placement.source,
                            expected_version=row.version,
                            input_revision=row.input_revision,
                            database_epoch=decision["database_epoch"],
                            action=QUEUED_SOURCE,
                            status="accepted",
                            created_at=now,
                            updated_at=now,
                        )
                    )
        await writes.flush(tx)
        if queued:
            await tx.connection.execute(insert(transitions), queued)
        changed = await publish_edges(
            tx.connection,
            source["objective_id"],
            source["input_revision"],
            requirement_ids,
            plan.dependencies,
            pending_items=pending_items,
        )
        return changed, retained

    async def append_native(
        self,
        tx: Transaction,
        objective: str,
        source_id: str,
        plan: int,
        pins: dict[str, NativeReference],
        now: str,
        *,
        optional: list[tuple[int, int]],
    ) -> None:
        conn = tx.connection
        source = (
            (
                await conn.execute(
                    select(
                        inputs,
                        inputs.c.id.label("cause_ref"),
                        inputs.c.request_epoch.label("database_epoch"),
                    ).where(inputs.c.id == source_id, inputs.c.objective_id == objective)
                )
            )
            .mappings()
            .one()
        )
        text = source["text"]
        groups: dict[str, list[tuple[int, int, NativeReference]]] = {}
        for start, end, ref in addressed_ranges(
            text, single_sentence=True, keep_execution_line=True
        ):
            if ref in pins:
                pin = pins[ref]
                end = start + len(text[start:end].rstrip())
                groups.setdefault(pin.run_id or pin.session_id, []).append((start, end, pin))
        previous = await conn.scalar(
            select(func.max(targets.c.proposal_index)).where(
                targets.c.objective_id == objective,
                targets.c.input_revision == plan,
            )
        )
        for index, spans in enumerate(groups.values(), 0 if previous is None else previous + 1):
            start, end, first = spans[0]
            pin = max((p for _, _, p in spans), key=lambda p: p.specificity)
            clause = text[start:end]
            title = clause.partition(first.reference)[2].lstrip(' ":,;-\u2019\u201d\uff1a')
            row = HyperTargetResolution(
                id=placement_id("htarget"),
                version=1,
                objective_id=objective,
                source_input_id=source_id,
                input_revision=plan,
                proposal_index=index,
                outcome=(title or clause)[:240],
                workspace_reference=pin.reference,
                state="needs_choice",
                candidates=[],
                workspace=None,
                basis=None,
                work_item_id=None,
                answer_text=None,
            )
            requirement = await create_requirement(conn, row)
            if not pin.new_session_task:
                await original_tasks.record(conn, requirement, source, now)
            epoch = source["request_epoch"]
            await self.place_native(tx, row, source, epoch, requirement, pin, reconsider=True)
            await native_bindings.bind(
                conn, row, native_bindings.input_key(source_id, pin.reference), epoch, now
            )
            await store_outcome(tx, row, requirement, now)
            await conn.execute(
                insert(source_spans),
                [
                    dict(
                        objective_id=objective,
                        source_input_id=source_id,
                        source_revision=source["input_revision"],
                        start_offset=start,
                        end_offset=end,
                        plan_revision=plan,
                        owner_index=index,
                        participant_indices=[index],
                        joint_required=False,
                    )
                    for start, end in split_optional_ranges(
                        text, ((left, right) for left, right, _ in spans), optional
                    )
                ],
            )
            if row.work_item_id:
                await refresh_readiness(conn, objective, plan, items=[row.work_item_id])
        await bind_receiver_settings(conn, source_id, plan)

    async def place_native(
        self,
        tx: Transaction,
        row: HyperTargetResolution,
        source: RowMapping,
        epoch: str,
        requirement_id: str,
        pin: NativeReference,
        *,
        reconsider: bool,
        prior_owner: str | None = None,
    ) -> None:
        if pin.new_session_task:
            await self.register(
                tx,
                row,
                pin.workspace,
                "existing_session",
                source=source,
                requirement_id=requirement_id,
                prior_owner=prior_owner,
                require_original=False,
            )
            return
        current = await lookup(tx.connection, pin.workspace.id)
        row.workspace_reference = pin.reference
        workspace = pin.workspace
        eligible = None
        if len(current) == 1 and current[0].location_epoch == workspace.location_epoch:
            workspace = current[0]
            if (
                reconsider
                and pin.run_id
                and pin.source_version
                and not (
                    pin.reference.startswith("session_")
                    and await adoptions.multiple_developments(tx.connection, pin.session_id)
                )
            ):
                try:
                    eligible = await adoptions.verify(tx.connection, pin.run_id, pin.source_version)
                except ServiceError as error:
                    if error.status_code != 409:
                        raise
        await self.register(
            tx,
            row,
            workspace,
            "native_run" if eligible and eligible.run_status in adoptions.LIVE else "native_task",
            source=source,
            requirement_id=requirement_id,
            prior_owner=None,
            require_original=eligible is None,
        )
        if eligible and row.work_item_id:
            await adoptions.record(
                tx,
                row.work_item_id,
                row.objective_id,
                epoch,
                row.input_revision,
                row.version,
                eligible,
            )

    async def register(
        self,
        tx: Transaction,
        row: HyperTargetResolution,
        workspace: HyperWorkspaceSummary,
        basis: TargetBasis,
        *,
        source: RowMapping,
        requirement_id: str,
        prior_owner: str | None,
        require_original: bool,
    ) -> bool:
        rows = PlacementRows(
            row.objective_id, source["execution_settings"] or {}, row.input_revision
        )
        added = rows.register(row, workspace, basis, requirement_id, prior_owner, require_original)
        await rows.flush(tx)
        return added

    async def change(
        self,
        objective_id: str,
        resolution_id: str,
        body: HyperTargetLookup | HyperTargetAnswer | HyperTaskAdoption,
        key: str,
        version: int,
    ) -> MutationResult:
        path = f"/api/v1/hyperagent/objectives/{objective_id}/target-resolutions"
        if isinstance(body, HyperTargetAnswer):
            path += f"/{resolution_id}/answer"
        elif isinstance(body, HyperTaskAdoption):
            path = f"/api/v1/hyperagent/objectives/{objective_id}/adoptions"
        offered: list[HyperWorkspaceSummary] = []

        async def prepare() -> None:
            if isinstance(body, HyperTargetLookup):
                async with self.database.engine.connect() as connection:
                    await connection.exec_driver_sql("BEGIN")
                    offered.extend(await lookup(connection, body.reference.strip(), search=True))

        async def save(tx: Transaction) -> MutationResult:
            result = (
                (
                    await tx.connection.execute(
                        select(
                            targets,
                            plan_extensions.added_at(targets).label("source_input_revision"),
                            objectives.c.intent,
                            objectives.c.review_required,
                            objectives.c.input_revision.label("current_revision"),
                        )
                        .join(objectives, objectives.c.id == targets.c.objective_id)
                        .where(
                            targets.c.id == resolution_id, targets.c.objective_id == objective_id
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
            if result is None:
                raise missing()
            row = detail(result)
            if row.basis == "existing_session" and isinstance(body, HyperTaskAdoption):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "This instruction starts an independent task in the selected session.",
                    409,
                    details={"reason": "new_development_required"},
                )
            pin = (
                await native_bindings.for_target(tx.connection, row.id)
                if row.basis in ("native_task", "native_run")
                else None
            )
            if pin:
                row.original_execution_ref = pin.reference
            adoption = None
            if (
                result["intent"] != "active"
                or result["review_required"]
                or result["current_revision"] != row.input_revision
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "This objective no longer accepts this choice.",
                    409,
                )
            if (
                isinstance(body, HyperTaskAdoption)
                and row.work_item_id
                and await adoptions.same_decision(
                    tx.connection, row.work_item_id, body, row.input_revision, version, row.version
                )
            ):
                row.adoption_run_id = body.run_id
                return choice_receipt(row)
            if row.version != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The workspace choice changed.", 412)
            if row.workspace and not isinstance(body, HyperTaskAdoption):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "This outcome already has a workspace.", 409
                )
            await require_activation(tx.connection)
            selected: tuple[HyperWorkspaceSummary, TargetBasis] | None
            if isinstance(body, HyperTaskAdoption):
                adoption = await adoptions.verify(
                    tx.connection, body.run_id, body.source_version, item=row.work_item_id
                )
                if pin and not adoptions.accepts_reference(pin, adoption):
                    raise adoptions.changed()
                matches = await lookup(tx.connection, adoption.workspace_id)
                if (
                    len(matches) != 1
                    or row.workspace
                    and row.workspace.id != adoption.workspace_id
                    or pin
                    and pin.workspace.location_epoch != matches[0].location_epoch
                ):
                    raise adoptions.changed()
                if row.existing_task_required and row.workspace:
                    if row.workspace.location_epoch != matches[0].location_epoch:
                        raise adoptions.changed()
                elif row.state == "needs_choice":
                    choice = next(
                        (w for w in row.candidates if w.id == adoption.workspace_id), None
                    )
                    if choice is None:
                        raise adoptions.changed()
                    await self.require_live(tx.connection, [choice])
                selected = (
                    matches[0],
                    "native_run" if adoption.run_status in adoptions.LIVE else "native_task",
                )
                answer_text = body.run_id
            elif isinstance(body, HyperTargetLookup):
                await self.require_live(tx.connection, offered)
                reference = body.reference.strip()
                selected = self.policy.exact(reference, offered)
                if (
                    selected
                    and self.policy.exact(reference, await lookup(tx.connection, reference))
                    != selected
                ):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The workspace choice changed. Look it up again.",
                        409,
                    )
                previous_choice = (row.workspace_reference, row.candidates, row.state)
                row.workspace_reference = reference
                row.candidates = offered
                row.state = "needs_choice" if offered else "needs_reference"
                if not selected and previous_choice == (reference, offered, row.state):
                    return choice_receipt(row)
                answer_text = body.reference
            else:
                resolved = self.policy.answer(body.text, row.candidates)
                if resolved is None:
                    raise ServiceError(
                        ErrorCode.INVALID_REQUEST,
                        "Choose a workspace from the offered candidates.",
                        422,
                    )
                choice, matched_aliases = resolved
                await self.require_live(tx.connection, [choice])
                for matched_alias in matched_aliases:
                    exact = self.policy.exact(
                        matched_alias, await lookup(tx.connection, matched_alias)
                    )
                    if not exact or exact[0].id != choice.id:
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT,
                            "This alias is ambiguous. Use the offered workspace ID or path.",
                            409,
                        )
                selected = (choice, "user_choice")
                answer_text = body.text
            added_requirement = False
            checked_node = None
            if selected:
                source = (
                    (
                        await tx.connection.execute(
                            select(inputs).where(inputs.c.id == row.source_input_id)
                        )
                    )
                    .mappings()
                    .one()
                )
                checked_node = (
                    await tx.connection.execute(
                        select(plan_outcomes.c.requirement_id, requirements.c.owner_item_id)
                        .join(requirements, requirements.c.id == plan_outcomes.c.requirement_id)
                        .where(
                            plan_outcomes.c.objective_id == objective_id,
                            plan_outcomes.c.input_revision == row.input_revision,
                            plan_outcomes.c.proposal_index == row.proposal_index,
                        )
                    )
                ).first()
                if checked_node is None:
                    # Historical choices can still be registered without making them ready.
                    requirement_id, prior_owner = await requirement_for(
                        tx.connection, row, selected[0], source["execution_settings"] or {}
                    )
                else:
                    requirement_id, prior_owner = checked_node
                if adoption:
                    if checked_node is None or explicitly_excluded(
                        workspace_exclusions(source["text"]),
                        selected[0].id,
                        selected[0].root_path,
                        selected[0].name,
                        *selected[0].aliases,
                    ):
                        raise adoptions.changed()
                    if prior_owner:
                        available = await tx.connection.scalar(
                            select(work_items.c.id).where(
                                work_items.c.id == prior_owner,
                                work_items.c.session_id.is_(None),
                                work_items.c.intent == "active",
                                work_items.c.management_state == "managed",
                                work_items.c.dispatch_state.in_(
                                    (*UNSTARTED, "dispatch_blocked")
                                    if row.basis in ("native_task", "native_run")
                                    else UNSTARTED
                                ),
                            )
                        )
                        if not available:
                            raise adoptions.changed()
                added_requirement = await self.register(
                    tx,
                    row,
                    *selected,
                    source=source,
                    requirement_id=requirement_id,
                    prior_owner=prior_owner,
                    require_original=adoption is None
                    and bool(
                        await original_tasks.unassigned(
                            tx.connection, objective_id, self.policy, requirement=requirement_id
                        )
                    ),
                )
                row.answer_text = answer_text
                if adoption and row.work_item_id:
                    await adoptions.record(
                        tx,
                        row.work_item_id,
                        objective_id,
                        body.database_epoch,
                        row.input_revision,
                        version,
                        adoption,
                    )
                    row.adoption_run_id = adoption.run_id
            await self.save_choice(
                tx,
                row,
                version,
                checked_node=checked_node is not None,
                added_requirement=added_requirement,
            )
            return choice_receipt(row)

        resolved = await self.database.mutate(
            "POST",
            path,
            key,
            body.model_dump(mode="json"),
            save,
            semantic_headers={"If-Match": f'"{version}"'},
            expected_database_epoch=body.database_epoch,
            prepare=prepare if isinstance(body, HyperTargetLookup) else None,
        )
        if isinstance(body, HyperTargetLookup) and offered:
            await check_on_lookup(self.database, body.reference.strip(), offered)
        return resolved

    async def bind_registered_directory(
        self, tx: Transaction, job_id: str, result: WorkspaceRegistrationJobResult
    ) -> None:
        waiting = await waiting_targets(tx, job_id, result.source_input_id)
        if not waiting:
            return
        workspace = await lookup(tx.connection, result.workspace_id)
        if len(workspace) != 1 or workspace[0].root_path != result.root_path:
            return
        owner = workspace[0]
        source = (
            (
                await tx.connection.execute(
                    select(inputs).where(inputs.c.id == result.source_input_id)
                )
            )
            .mappings()
            .one()
        )
        if explicitly_excluded(
            workspace_exclusions(source["text"]),
            owner.id,
            owner.root_path,
            owner.name,
            *owner.aliases,
        ):
            return
        assigned: dict[str, str | None] = {}
        continuations = await original_tasks.unassigned(
            tx.connection,
            source["objective_id"],
            self.policy,
            requirement=waiting[0]["requirement_id"] if len(waiting) == 1 else None,
        )
        for snapshot in waiting:
            row = detail(snapshot)
            requirement = snapshot["requirement_id"]
            prior = assigned.get(requirement, snapshot["owner_item_id"])
            if (
                prior
                and await tx.connection.scalar(
                    select(work_items.c.workspace_id).where(work_items.c.id == prior)
                )
                != owner.id
            ):
                continue
            added = await self.register(
                tx,
                row,
                owner,
                "path",
                source=source,
                requirement_id=requirement,
                prior_owner=prior,
                require_original=requirement in continuations,
            )
            assigned[requirement] = row.work_item_id
            await self.save_choice(tx, row, row.version, checked_node=True, added_requirement=added)

    async def save_choice(
        self,
        tx: Transaction,
        row: HyperTargetResolution,
        version: int,
        *,
        checked_node: bool,
        added_requirement: bool,
    ) -> None:
        objective_id = row.objective_id
        now = utc_now().isoformat()
        row.version = await tx.update_versioned(
            targets,
            row.id,
            version,
            {
                **row.model_dump(
                    mode="json",
                    include={
                        "workspace_reference",
                        "state",
                        "candidates",
                        "workspace",
                        "basis",
                        "work_item_id",
                        "answer_text",
                    },
                ),
                "updated_at": now,
            },
        )
        if checked_node and row.work_item_id:
            await bind_receiver_settings(
                tx.connection, row.source_input_id, row.input_revision, selected=row.id
            )
            await bind_dependencies(
                tx.connection, objective_id, row.input_revision, touched=row.proposal_index
            )
            await refresh_readiness(tx.connection, objective_id, row.input_revision)
            tx.may_unblock_runs = True
        if row.work_item_id:
            await subject_changed(tx, objective_id, "workspace_choice", row.id)
        else:
            await publish_subject(
                tx, objective_id, "workspace_choice", row.id, row.version, {}, utc_now()
            )
        current = await tx.connection.scalar(
            update(objectives)
            .where(objectives.c.id == objective_id)
            .values(
                version=objectives.c.version + 1,
                requirements_revision=objectives.c.requirements_revision + int(added_requirement),
                updated_at=now,
            )
            .returning(objectives.c.version)
        )
        await tx.append_event(
            EventDraft(
                type="hyper.objective.changed",
                payload={"objective_id": objective_id, "version": current},
            )
        )

    async def require_live(
        self, connection: AsyncConnection, offered: list[HyperWorkspaceSummary]
    ) -> None:
        if not offered:
            return
        if len(await live_candidates(connection, offered)) != len(offered):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The workspace changed. Look it up again.", 409
            )
