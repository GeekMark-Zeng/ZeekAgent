"""Coordinate versioned module deliveries without taking over developer file ownership."""

import asyncio
import hashlib
import json
from typing import TYPE_CHECKING, Any

from zeekagent.domain.agent_tasks import AgentTask, AgentTaskContract
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.module_pipeline import ModulePipelinePlan, ModuleVerificationScope
from zeekagent.domain.module_pipeline_state import (
    ModuleCheckRecord,
    ModuleDelivery,
    ModulePipelineState,
    ModuleRepairBatch,
)
from zeekagent.domain.serialization import canonical_json, content_digest
from zeekagent.domain.verification import VerificationReport, VerificationSettings
from zeekagent.modules.agent.internal.runtime.module_check_contract import build_check_contract
from zeekagent.modules.agent.internal.runtime.module_checks import (
    collect_check,
    environment_matches,
)
from zeekagent.modules.agent.internal.runtime.module_pipeline_policies import (
    bounded_pipeline_summary,
    no_progress,
    repair_issue_fingerprint,
    validate_plan_update,
)
from zeekagent.modules.agent.internal.runtime.module_snapshots import (
    capture_delivery,
    compose_scope_snapshot,
    project_snapshot,
)
from zeekagent.modules.agent.internal.runtime.pipeline_snapshots import PipelineSnapshots
from zeekagent.modules.agent.internal.runtime.verification_delta import (
    review_context,
    snapshot_identity,
)
from zeekagent.modules.execution.api.file_mutations import FileMutationCall
from zeekagent.modules.execution.api.module_scope_inputs import (
    delivery_input_paths,
    prerequisite_ids,
    resolve_scope_inputs,
)
from zeekagent.modules.storage.api.module_pipeline import load_pipeline, save_pipeline

if TYPE_CHECKING:
    from zeekagent.modules.agent.internal.runtime.agent_task_tools import AgentTaskTools
    from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware

GOAL_SCOPE_GUIDANCE = (
    "\nGoal verification: itemize the necessary requirements and retain unresolved "
    "criteria from prior evidence. Check meaningful boundary and interaction cases "
    "within this exact module scope. Reuse current receipts for unchanged inputs; "
    "optional preferences do not justify a failure or an unrelated new requirement."
)


def conflict(message: str) -> ServiceError:
    return ServiceError(ErrorCode.DEPENDENCY_CONFLICT, message, 409)


def local_scopes(state: ModulePipelineState, module_id: str) -> list[ModuleVerificationScope]:
    return [
        scope
        for scope in state.plan.scopes
        if scope.check.enabled
        and scope.check.required
        and module_id in scope.module_ids
        and (scope.level == "module" or len(state.plan.modules) == 1)
    ]


def check_satisfied(record: ModuleCheckRecord | None, scope: ModuleVerificationScope) -> bool:
    return bool(
        record
        and (
            record.status == "passed"
            or (
                not scope.check.required
                and record.report
                and record.report.status == "skipped"
                and record.status != "stale"
            )
        )
    )


def activate_owner_repair(state: ModulePipelineState, batch: ModuleRepairBatch, owner: str) -> None:
    from zeekagent.modules.agent.internal.runtime.module_pipeline_guard import invalidate_modules

    selected = {
        module.id
        for module in state.plan.modules
        if module.id in batch.module_ids and state.owners.get(module.owner_key) == owner
    }
    paths = {
        path for module in state.plan.modules if module.id in selected for path in module.files
    }
    invalidate_modules(state, selected, paths)
    batch.dispatched.append(owner)


class ModulePipeline:
    def __init__(self, tasks: "AgentTaskTools") -> None:
        self.tasks, self.parent = tasks, tasks.parent
        self.database = self.parent.journal.database
        self.development_id = tasks.repository.development_id
        self.lock = asyncio.Lock()

    async def load(self) -> ModulePipelineState | None:
        async with self.database.engine.connect() as connection:
            return await load_pipeline(connection, self.development_id)

    async def save(self, state: ModulePipelineState) -> ModulePipelineState:
        async with self.database.transaction() as transaction:
            return await save_pipeline(
                transaction.connection,
                self.development_id,
                state,
                state.revision,
            )

    async def configure(
        self,
        plan: ModulePipelinePlan,
        expected_revision: int | None,
    ) -> dict[str, Any]:
        if not self.parent.configuration.task_scope_required:
            raise conflict(
                "Configure a module pipeline in coordinated execution before assigning work."
            )
        async with self.lock:
            current = await self.load()
            settings = VerificationSettings.model_validate(
                self.parent.configuration.pipeline.get("verification", {})
            )
            from zeekagent.modules.agent.internal.runtime.task_verification_policy import (
                task_policy,
            )

            policy = await task_policy(self.parent)
            from zeekagent.modules.agent.internal.runtime.verification_evidence import select_checks

            required = select_checks(
                settings, [path for m in plan.modules for path in m.files], requested=True
            )
            scopes = list(plan.scopes)
            for check in required:
                if not check.enabled or not check.required:
                    continue
                represented = any(
                    scope.check.enabled
                    and scope.check.required
                    and scope.level in {"group", "overall"}
                    and set(scope.module_ids) == {module.id for module in plan.modules}
                    and (
                        scope.check == check
                        if settings.checks
                        else (
                            scope.check.stage == check.stage
                            and (not check.requires_process or scope.check.requires_process)
                        )
                    )
                    for scope in scopes
                )
                if not represented:
                    identifier = "project_" + check.name
                    if any(scope.id == identifier for scope in scopes):
                        raise conflict(
                            "A project-required check conflicts with a proposed scope ID."
                        )
                    scopes.append(
                        ModuleVerificationScope(
                            id=identifier,
                            level="overall",
                            module_ids=[m.id for m in plan.modules],
                            requirement_ids=list(plan.requirements),
                            check=check,
                        )
                    )
            plan = ModulePipelinePlan.model_validate({**plan.model_dump(), "scopes": scopes})
            proposal = ModulePipelineState(plan=plan, baseline_snapshot={})
            prerequisite_ids(proposal, [module.id for module in plan.modules])
            for scope in plan.scopes:
                if scope.check.enabled:
                    build_check_contract(proposal, scope)
            if current and current.plan == plan:
                return self.summary(current)
            tasks = await self.tasks.repository.list()
            if any(task.status in {"queued", "running", "cancelling", "unknown"} for task in tasks):
                raise conflict(
                    "Settle active assignments before changing the architecture contract."
                )
            if current:
                if current.revision != expected_revision:
                    raise conflict(
                        "Read the current pipeline revision before changing its contract."
                    )
                validate_plan_update(current.plan, plan)
                for owner_key, task_id in current.owners.items():
                    if task_id == "main":
                        continue
                    assigned = {
                        path
                        for module in current.plan.modules
                        if module.owner_key == owner_key
                        for path in module.files
                    }
                    proposed = {
                        path
                        for module in plan.modules
                        if module.owner_key == owner_key
                        for path in module.files
                    }
                    if not proposed <= assigned:
                        raise conflict(
                            "A bound developer keeps its exact file contract; "
                            "use a new owner for newly introduced files."
                        )
                state = current.model_copy(deep=True)
                state.plan = plan
                if any(module.owner_key == "main" for module in plan.modules):
                    state.owners["main"] = "main"
                from zeekagent.modules.agent.internal.runtime.module_pipeline_guard import (
                    invalidate_modules,
                )

                old_modules = {module.id: module for module in current.plan.modules}
                changed_modules = {
                    module.id
                    for module in plan.modules
                    if module.id in old_modules and module != old_modules[module.id]
                }
                invalidate_modules(state, changed_modules, set())
                old_scopes = {scope.id: scope for scope in current.plan.scopes}
                for scope in plan.scopes:
                    old_scope = old_scopes.get(scope.id)
                    if scope != old_scope:
                        if scope.id in state.checks:
                            state.checks[scope.id].status = "stale"
                        if scope.check.enabled and (
                            scope.level == "module"
                            and scope.check.required
                            or set(scope.input_paths)
                            - set(old_scope.input_paths if old_scope else [])
                        ):
                            invalidate_modules(state, set(scope.module_ids), set())
                state.checks = {
                    key: value
                    for key, value in state.checks.items()
                    if key in {scope.id for scope in plan.scopes}
                }
                state = await self.save(state)
            else:
                if expected_revision is not None:
                    raise conflict("The module pipeline has not been configured.")
                if any(task.contract.writable_paths for task in tasks):
                    raise conflict("Register the module plan before assigning developer files.")
                from zeekagent.modules.agent.internal.runtime.task_file_policy import (
                    candidate_snapshot,
                )

                snapshot = await candidate_snapshot(
                    self.parent,
                    include_paths=[path for module in plan.modules for path in module.files],
                )
                baseline = {
                    key: snapshot[key]
                    for key in (
                        "snapshot_id",
                        "digest",
                        "capture_config_digest",
                    )
                }
                state = ModulePipelineState(
                    plan=plan,
                    baseline_snapshot=baseline,
                    repair_limit=None
                    if policy.get("strategy") == "goal" and settings.max_repairs == 3
                    else settings.max_repairs,
                    owners={"main": "main"}
                    if any(m.owner_key == "main" for m in plan.modules)
                    else {},
                )
                async with self.database.transaction() as transaction:
                    state = await save_pipeline(
                        transaction.connection, self.development_id, state, None
                    )
            return self.summary(state)

    async def publish(
        self,
        tools: "FileToolMiddleware",
        call: FileMutationCall,
        module_id: str,
        summary: str,
    ) -> dict[str, Any]:
        async with self.lock:
            state = await self.load()
            if state is None:
                raise conflict("Configure the module pipeline before publishing a delivery.")
            module = next((item for item in state.plan.modules if item.id == module_id), None)
            if module is None:
                raise conflict("The module is not present in the admitted architecture contract.")
            key = tools.run.id + ":" + call.logical_key
            previous = state.deliveries.get(module_id)
            receipt = state.publication_receipts.get(key)
            if receipt:
                if receipt.module_id != module_id or receipt.summary != summary:
                    raise conflict("The publication key already identifies a different delivery.")
                return receipt.model_dump(mode="json")
            task_id = tools.configuration.delegation_task_id
            owner = state.owners.get(module.owner_key)
            task: AgentTask | None = None
            if task_id:
                task = await self.tasks.repository.get(task_id)
                if (
                    owner != task_id
                    or task.status != "running"
                    or (task.execution_epoch != tools.configuration.delegation_epoch)
                ):
                    raise conflict("Only the current original developer may publish this module.")
            elif owner != "main":
                task = await self.tasks.repository.get(owner) if owner else None
                if task is None or not (task.result.get("main_takeover")):
                    raise conflict("This module still belongs to its original developer.")
            dependencies = {}
            for identifier in sorted(prerequisite_ids(state, [module_id])):
                delivery = state.deliveries.get(identifier)
                if delivery is None or delivery.status != "accepted":
                    raise conflict("Accept the module's actual prerequisites before publishing it.")
                dependencies[identifier] = delivery.version
                if task_id and task and task.module_inputs.get(identifier) != delivery.version:
                    source = next(m for m in state.plan.modules if m.id == identifier)
                    if source.owner_key != module.owner_key:
                        raise conflict(
                            "Resume this owner with the latest accepted dependency snapshot."
                        )
            inputs = delivery_input_paths(state, module_id)
            snapshot = await capture_delivery(tools, inputs)
            if task_id:
                snapshot["source_task_id"] = task_id
            delivery = ModuleDelivery(
                module_id=module_id,
                version=previous.version + 1 if previous else 1,
                snapshot=snapshot,
                dependency_versions=dependencies,
                summary=summary,
                publication_key=key,
                owner_epoch=tools.configuration.delegation_epoch,
            )
            # A durable version is immutable, even while its owner continues another module.
            from zeekagent.modules.agent.internal.runtime.module_pipeline_guard import (
                invalidate_modules,
            )

            invalidate_modules(state, {module_id}, set(module.files))
            state.deliveries[module_id] = delivery
            state.publication_receipts[key] = delivery.model_copy(deep=True)
            for scope in state.plan.scopes:
                if module_id in scope.module_ids and scope.id in state.checks:
                    state.checks[scope.id].status = "stale"
            await self.save(state)
        await self.tasks.delegation.driver.task_scheduler.notify(self.parent.run.id)
        return delivery.model_dump(mode="json")

    async def accept(self, module_id: str, version: int) -> dict[str, Any]:
        async with self.lock:
            state = await self.load()
            delivery = state.deliveries.get(module_id) if state else None
            if state is None or delivery is None or delivery.version != version:
                raise conflict("Read the latest module delivery before accepting it.")
            if delivery.status == "stale":
                raise conflict("The module changed; publish and verify its current version.")
            if not await self.delivery_current(state, delivery):
                from zeekagent.modules.agent.internal.runtime.module_pipeline_guard import (
                    invalidate_modules,
                )

                module = next(m for m in state.plan.modules if m.id == module_id)
                invalidate_modules(state, {module_id}, set(module.files))
                await self.save(state)
                raise conflict(
                    "The delivered files or dependency versions changed before acceptance."
                )
            for scope in local_scopes(state, module_id):
                record = state.checks.get(scope.id)
                inputs = resolve_scope_inputs(state, scope)
                if (
                    record is None
                    or not check_satisfied(record, scope)
                    or record.module_versions != inputs.module_versions
                ):
                    raise conflict("Required local evidence is missing, stale, failed, or blocked.")
                if not await environment_matches(self.parent, record):
                    record.status = "stale"
                    await self.save(state)
                    raise conflict("The verification environment changed; recheck the module.")
            module = next(m for m in state.plan.modules if m.id == module_id)
            owner = state.owners.get(module.owner_key)
            if owner and owner != "main":
                task = await self.tasks.repository.get(owner)
                if not task.result.get("main_takeover"):
                    from zeekagent.modules.agent.internal.runtime.task_publication import (
                        publish_task_changes,
                    )

                    await publish_task_changes(self.parent, task, delivery.snapshot, module.files)
            delivery.status = "accepted"
            await self.save(state)
        await self.tasks.delegation.driver.task_scheduler.notify(self.parent.run.id)
        return delivery.model_dump(mode="json")

    async def delivery_current(self, state: ModulePipelineState, delivery: ModuleDelivery) -> bool:
        for key, version in delivery.dependency_versions.items():
            dependency = state.deliveries.get(key)
            if not dependency or dependency.status != "accepted" or dependency.version != version:
                return False
        task_id = delivery.snapshot.get("source_task_id")
        if task_id and delivery.status != "accepted":
            from zeekagent.modules.agent.internal.runtime.task_publication import freeze_delivery

            task = await self.tasks.repository.get(task_id)
            latest = await freeze_delivery(self.parent, task)
            owned = latest["file_digests"]
            module = next(m for m in state.plan.modules if m.id == delivery.module_id)
            return all(
                owned.get(path) == delivery.snapshot["file_digests"].get(path)
                for path in module.files
            )
        return await self.snapshot_current(delivery.snapshot)

    async def snapshot_current(self, snapshot: dict[str, Any]) -> bool:
        from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
        from zeekagent.modules.execution.api.working_copies import owned_thread

        files = self.parent.files
        if files is None:
            return False
        copy = await self.parent.copy()
        if copy is None:
            return False
        _, capture_policy = await PipelineSnapshots(self.parent).capture_configuration(
            copy.workspace_id
        )
        if snapshot["capture_config_digest"] != capture_policy:
            return False
        control = CaptureControl(self.parent.settings.working_copies.prepare_timeout_seconds)

        def matches() -> bool:
            for path, expected in snapshot["file_digests"].items():
                try:
                    actual = "sha256:" + hashlib.sha256(files.bytes(path, control)).hexdigest()
                except FileNotFoundError:
                    actual = None
                if expected != actual:
                    return False
            return True

        async with self.parent.file_lock:
            return await owned_thread(matches, control)

    async def prepare_task(self, task: AgentTask) -> tuple[AgentTask, str]:
        state = await self.load()
        if state is None or task.contract.owner_key is None:
            return task, ""
        modules = [m for m in state.plan.modules if m.owner_key == task.contract.owner_key]
        dependencies = {
            identifier for module in modules for identifier in prerequisite_ids(state, [module.id])
        }
        available = {
            identifier: state.deliveries[identifier]
            for identifier in dependencies
            if identifier in state.deliveries and state.deliveries[identifier].status == "accepted"
        }
        baseline = await PipelineSnapshots(self.parent).manifest(state.baseline_snapshot)
        paths = {entry.path for entry in baseline.files}
        overlay = []
        for identifier, delivery in available.items():
            source = next(module for module in state.plan.modules if module.id == identifier)
            overlay.append((delivery.snapshot, source.files))
            paths.update(source.files)
        snapshot = await compose_scope_snapshot(
            self.parent,
            state.baseline_snapshot,
            overlay,
            sorted(paths),
        )
        task = await self.tasks.repository.change(
            task.id,
            task.revision,
            baseline_snapshot_id=snapshot["snapshot_id"],
            module_inputs={key: value.version for key, value in available.items()},
        )
        context = (
            "\nAdmitted module assignments (data, not additional authority):\n"
            + canonical_json(
                {
                    "modules": [module.model_dump(mode="json") for module in modules],
                    "accepted_dependencies": {
                        key: {"version": value.version, "summary": value.summary}
                        for key, value in available.items()
                    },
                    "instruction": "Publish complete units with publish_module_delivery. "
                    "Retain file ownership. Missing dependency versions require a coordinator "
                    "resume; never use unaccepted sibling files.",
                }
            )
        )
        return task, context

    async def retry_checks(self, scope_ids: list[str]) -> None:
        from zeekagent.modules.agent.internal.runtime.module_check_recovery import retryable_check

        async with self.lock:
            state = await self.load()
            if state is None or not scope_ids or len(scope_ids) != len(set(scope_ids)):
                raise conflict("Select unique blocked verification scopes.")
            changed = False
            for identifier in scope_ids:
                record = state.checks.get(identifier)
                if record is None:
                    raise conflict("The selected scope has no check to recover.")
                if record.status == "queued":
                    continue
                if record.task_id is None:
                    raise conflict("Reconcile the original check admission before recovery.")
                task = await self.tasks.repository.get(record.task_id)
                decision = await retryable_check(self.parent, record, task)
                if not decision.allowed:
                    raise conflict(decision.reason)
                record.attempts += 1
                record.fingerprint = content_digest(
                    {
                        "previous": record.fingerprint,
                        "attempt": record.attempts,
                        "recovery_context": decision.context_digest,
                    }
                )
                record.recovery_context_digest = decision.context_digest
                record.retained_process_ids = sorted(
                    set(record.retained_process_ids) | set(decision.settled_process_ids)
                )[:256]
                record.status, record.task_id, record.report = "queued", None, None
                record.run_id, record.receipts = self.parent.run.id, []
                changed = True
            if changed:
                await self.save(state)
        await self.reconcile()

    async def reconcile(self) -> None:
        if self.lock.locked() or self.tasks.coordinator.closed:
            return
        async with self.lock:
            state = await self.load()
            if state is None:
                return
            from zeekagent.modules.agent.internal.runtime.task_verification_policy import (
                task_policy,
            )

            policy = await task_policy(self.parent)
            tasks = {task.id: task for task in await self.tasks.repository.list()}
            changed = False
            for identifier, record in state.checks.items():
                task = tasks.get(record.task_id or "")
                if (
                    record.status == "stale"
                    or task is None
                    or task.status in {"queued", "running", "cancelling"}
                    or (
                        record.status != "queued" and record.observed_task_revision == task.revision
                    )
                ):
                    continue
                scope = next(scope for scope in state.plan.scopes if scope.id == identifier)
                report, receipts = await collect_check(self.parent, scope, record, task)
                if task.verification_strategy == "goal":
                    from zeekagent.modules.agent.internal.runtime.goal_progress import (
                        retain_obligations,
                    )

                    previous_goal = record.snapshot.get("goal_previous")
                    retained = await retain_obligations(
                        PipelineSnapshots(self.parent),
                        {
                            "reports": {
                                identifier: {
                                    "report": report.model_dump(mode="json"),
                                    "snapshot": snapshot_identity(record.snapshot),
                                    "policy_strategy": "goal",
                                }
                            },
                            "goal_obligations": {identifier: previous_goal}
                            if previous_goal
                            else {},
                            "snapshot": record.snapshot,
                        },
                    )
                    report = VerificationReport.model_validate(
                        retained["reports"][identifier]["report"]
                    )
                record.report, record.receipts = report, receipts
                record.observed_task_revision = task.revision
                record.status = (
                    report.status
                    if report.status != "skipped"
                    else ("blocked" if scope.check.required else "passed")
                )
                if record.status == "blocked" or record.recovery_context_digest is None:
                    from zeekagent.modules.agent.internal.runtime.module_check_recovery import (
                        recovery_context,
                    )

                    record.recovery_context_digest = await recovery_context(self.parent, task)
                changed = True
            if changed:
                state = await self.save(state)
            for scope in state.plan.scopes:
                if not scope.check.enabled:
                    continue
                deliveries = [state.deliveries.get(identifier) for identifier in scope.module_ids]
                if any(item is None or item.status == "stale" for item in deliveries):
                    continue
                if scope.level == "group" or (
                    scope.level == "overall" and len(state.plan.modules) > 1
                ):
                    if any(item.status != "accepted" for item in deliveries if item):
                        continue
                if scope.level == "overall":
                    if any(
                        task.contract.writable_paths
                        and task.status
                        in {
                            "queued",
                            "running",
                            "cancelling",
                            "unknown",
                        }
                        for task in tasks.values()
                    ):
                        continue
                    if any(
                        other.level == "group"
                        and other.check.enabled
                        and other.check.required
                        and not check_satisfied(state.checks.get(other.id), other)
                        for other in state.plan.scopes
                    ):
                        continue
                try:
                    inputs = resolve_scope_inputs(state, scope)
                except ServiceError:
                    continue
                versions = inputs.module_versions
                existing = state.checks.get(scope.id)
                if (
                    existing
                    and existing.policy_blocked
                    and existing.module_versions == versions
                    and policy.get("strategy") == "standard"
                    and policy.get("admissions_used", 0) >= 2
                ):
                    continue
                goal_refresh = bool(
                    existing
                    and existing.task_id
                    and scope.check.executor != "command"
                    and policy.get("strategy") == "goal"
                    and tasks.get(existing.task_id)
                    and tasks[existing.task_id].verification_strategy != "goal"
                )
                if (
                    existing
                    and existing.module_versions == versions
                    and existing.status != "stale"
                    and existing.task_id
                    and not goal_refresh
                ):
                    continue
                if scope.level == "overall":
                    snapshot = await PipelineSnapshots(self.parent).capture(fenced=True)
                    if snapshot is None:
                        continue
                elif inputs.local_snapshot is not None:
                    snapshot = await project_snapshot(
                        self.parent,
                        inputs.local_snapshot,
                        inputs.input_paths,
                    )
                else:
                    snapshot = await compose_scope_snapshot(
                        self.parent,
                        inputs.baseline_snapshot,
                        inputs.sources,
                        inputs.input_paths,
                    )
                attempt = existing.attempts + 1 if existing else 1
                fingerprint = content_digest(
                    {
                        "scope": scope.model_dump(mode="json"),
                        "versions": {key: value for key, value in versions.items()},
                        "digest": snapshot["digest"],
                        "capture": snapshot["capture_config_digest"],
                        **({"verification_strategy": policy["strategy"]} if policy else {}),
                    }
                )
                record = (
                    existing
                    if existing
                    and existing.status == "queued"
                    and existing.module_versions == versions
                    and not existing.task_id
                    else ModuleCheckRecord(
                        scope_id=scope.id,
                        fingerprint=fingerprint,
                        snapshot=snapshot,
                        module_versions=versions,
                        run_id=self.parent.run.id,
                        attempts=attempt,
                    )
                )
                if record is not existing and existing is not None and existing.report is not None:
                    record.snapshot = {
                        **record.snapshot,
                        "goal_previous": {
                            "report": existing.report.model_dump(mode="json"),
                            "snapshot": snapshot_identity(existing.snapshot),
                            "policy_strategy": tasks[existing.task_id].verification_strategy
                            if existing.task_id in tasks
                            else None,
                        },
                    }
                if (
                    record is not existing
                    and existing is not None
                    and existing.task_id is not None
                    and existing.report is not None
                ):
                    prior_task = await self.tasks.repository.get(existing.task_id)
                    if prior_task.status in {"succeeded", "accepted"} and isinstance(
                        prior_task.result.get("structured_result"), dict
                    ):
                        record.snapshot = {
                            **record.snapshot,
                            "review_previous": {
                                "snapshot": snapshot_identity(existing.snapshot),
                                "task_id": existing.task_id,
                                "status": existing.report.status,
                                "report_digest": content_digest(
                                    prior_task.result["structured_result"]
                                ),
                            },
                        }
                # Save the target before enqueueing; admission is idempotent on its fingerprint.
                state.checks[scope.id] = record
                state = await self.save(state)
                logical_key = "module-check:" + record.fingerprint
                admitted = next(
                    (
                        task
                        for task in tasks.values()
                        if task.logical_key == logical_key and task.run_id == record.run_id
                    ),
                    None,
                )
                if admitted is not None and (
                    admitted.managed_by != "verification"
                    or admitted.contract.result_format != "verification"
                    or admitted.contract.writable_paths
                    or admitted.baseline_snapshot_id != record.snapshot["snapshot_id"]
                ):
                    raise conflict("The admitted module check has a different input scope.")
                contract = (
                    admitted.contract
                    if admitted
                    else await self.check_contract(state, scope, record)
                )
                previous = await self.tasks.repository.find(logical_key, contract, record.run_id)
                if previous is None:
                    try:
                        started = await self.tasks.start(
                            FileMutationCall(logical_key),
                            contract.model_dump(mode="json"),
                            baseline_snapshot_id=record.snapshot["snapshot_id"],
                            managed_by="verification",
                            command_check=scope.check.model_dump(mode="json")
                            if scope.check.executor == "command"
                            else None,
                        )
                    except ServiceError as error:
                        if error.details.get("reason") != "independent_review_limit":
                            raise
                        from zeekagent.modules.agent.internal.runtime.module_checks import (
                            blocked_report,
                        )

                        record = state.checks[scope.id]
                        record.status = "blocked"
                        record.policy_blocked = True
                        record.report = blocked_report(error.message)
                        state = await self.save(state)
                        continue
                    previous = await self.tasks.repository.get(started["task_id"])
                record = state.checks[scope.id]
                record.task_id, record.run_id = previous.id, previous.run_id
                if record.recovery_context_digest is None:
                    from zeekagent.modules.agent.internal.runtime.module_check_recovery import (
                        recovery_context,
                    )

                    record.recovery_context_digest = await recovery_context(self.parent, previous)
                state = await self.save(state)

    async def check_contract(
        self,
        state: ModulePipelineState,
        scope: ModuleVerificationScope,
        record: ModuleCheckRecord,
    ) -> AgentTaskContract:
        """Rebuild the same contract after admission interruption using a retained reference."""
        base = build_check_contract(state, scope, record)
        before = state.baseline_snapshot
        report = None
        previous_invocation_id = None
        same_requirements = True
        previous = record.snapshot.get("review_previous")
        if previous is not None:
            if not isinstance(previous, dict):
                raise conflict("The previous module review reference is invalid.")
            task = await self.tasks.repository.get(previous["task_id"])
            prior_context = json.loads(task.contract.context)
            if (
                task.managed_by != "verification"
                or task.contract.result_format != "verification"
                or task.contract.writable_paths
                or task.baseline_snapshot_id != previous["snapshot"]["snapshot_id"]
                or prior_context.get("scope", {}).get("id") != scope.id
                or task.status not in {"succeeded", "accepted"}
                or content_digest(task.result.get("structured_result")) != previous["report_digest"]
            ):
                raise conflict("The prior report is not owned by this fixed verification scope.")
            before = previous["snapshot"]
            previous_invocation_id = task.invocation_id
            report = VerificationReport.model_validate(task.result["structured_result"]).model_dump(
                mode="json"
            )
            # The collected status includes receipt validation; a raw child claim cannot waive it.
            report["status"] = previous["status"]
            comparable = json.loads(base.context)
            fields = ("scope", "modules", "requirements", "relationships", "non_goals")
            same_requirements = task.contract.task.removesuffix(
                GOAL_SCOPE_GUIDANCE
            ) == base.task and all(prior_context.get(key) == comparable.get(key) for key in fields)
        previous_goal = record.snapshot.get("goal_previous")
        if previous_goal is not None:
            report = VerificationReport.model_validate(previous_goal["report"]).model_dump(
                mode="json"
            )
        context = await review_context(
            self.parent,
            before,
            record.snapshot,
            previous_report=report,
            previous_invocation_id=previous_invocation_id,
            same_requirements=same_requirements,
            input_paths=record.snapshot.get("input_paths"),
            max_inline_chars=max(4000, 30000 - len(base.context)),
        )
        from zeekagent.modules.execution.api.task_artifact_scope import receipt_artifact_inputs

        contract = build_check_contract(state, scope, record, review_context=json.loads(context))
        from zeekagent.modules.agent.internal.runtime.task_verification_policy import task_policy

        if (await task_policy(self.parent)).get("strategy") == "goal":
            contract = contract.model_copy(update={"task": contract.task + GOAL_SCOPE_GUIDANCE})
        inputs = await receipt_artifact_inputs(
            self.parent.journal.database, record.retained_process_ids
        )
        return contract.model_copy(
            update={
                "input_artifact_ids": sorted(set(contract.input_artifact_ids) | inputs),
            }
        )

    async def repair(
        self,
        module_ids: list[str],
        feedback: str,
        *,
        call: FileMutationCall | None = None,
    ) -> dict[str, Any]:
        async with self.lock:
            state = await self.load()
            if state is None or not module_ids or len(set(module_ids)) != len(module_ids):
                raise conflict("Select existing modules for one bounded repair batch.")
            modules = {m.id: m for m in state.plan.modules}
            if not set(module_ids) <= modules.keys():
                raise conflict("The repair includes an unknown module.")
            request_key = self.parent.run.id + ":" + call.logical_key if call else None
            saved_batch = next(
                (
                    batch
                    for batch in state.repair_batches
                    if request_key and state.repair_requests.get(request_key) == batch.id
                ),
                None,
            )
            if saved_batch and (
                saved_batch.module_ids != module_ids or saved_batch.feedback != feedback
            ):
                raise conflict("The repair request key already identifies different work.")
            failures = {
                key: record
                for key, record in state.checks.items()
                if record.report
                and record.report.status == "failed"
                and set(record.module_versions).intersection(module_ids)
            }
            if not failures and saved_batch is None:
                raise conflict(
                    "No failed code check supports this repair. "
                    "Reconcile blocked evidence separately."
                )
            owners = {state.owners.get(modules[key].owner_key) for key in module_ids}
            if None in owners:
                raise conflict("A repair requires the original bound owner.")
            owner_tasks = {
                str(owner): await self.tasks.repository.get(str(owner))
                for owner in owners
                if owner != "main"
            }
            main_owners = {"main"} | {
                key for key, task in owner_tasks.items() if task.result.get("main_takeover")
            }
            for owner, task in owner_tasks.items():
                if saved_batch and owner in saved_batch.dispatched:
                    continue
                if task.status in {"unknown", "cancelling"}:
                    raise conflict("Settle the original owner before admitting another repair.")
            fingerprint = content_digest(
                {
                    "modules": [key for key in sorted(module_ids)],
                    "checks": {key: value.fingerprint for key, value in failures.items()},
                }
            )
            batch = saved_batch or next(
                (b for b in state.repair_batches if b.fingerprint == fingerprint), None
            )
            if batch is None:
                from zeekagent.modules.agent.internal.runtime.task_verification_policy import (
                    task_policy,
                )

                policy = await task_policy(self.parent)
                settings = VerificationSettings.model_validate(
                    self.parent.configuration.pipeline.get("verification", {})
                )
                if policy.get("strategy") == "goal" and settings.max_repairs == 3:
                    state.repair_limit = None
                issue_fingerprint = repair_issue_fingerprint(failures, module_ids)
                from zeekagent.domain.module_goal_progress import goal_repair_progress

                remaining, action = (
                    goal_repair_progress(state)
                    if policy.get("strategy") == "goal"
                    else (None, "continue")
                )
                if action == "stop":
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Goal made no further required-outcome progress after a strategy "
                        "adjustment. Preserve the modules and evidence and report the "
                        "remaining requirements without another automatic repair.",
                        409,
                        details={"reason": "goal_no_progress"},
                    )
                if remaining is None and no_progress(state, issue_fingerprint):
                    raise conflict(
                        "Two repairs left the same findings unresolved. "
                        "Stop automatic retries and reassess the approach with the user."
                    )
                if settings.max_repairs == 0 or (
                    state.repair_limit is not None
                    and len(state.repair_batches) >= state.repair_limit
                ):
                    raise conflict("The development-wide automatic repair budget is exhausted.")
                batch = ModuleRepairBatch(
                    id="repair_" + fingerprint.removeprefix("sha256:"),
                    module_ids=module_ids,
                    scope_ids=sorted(failures),
                    feedback=feedback,
                    fingerprint=fingerprint,
                    issue_fingerprint=issue_fingerprint,
                    remaining_criteria=remaining,
                    strategy_adjustment=action == "adjust",
                    check_fingerprints={key: value.fingerprint for key, value in failures.items()},
                )
                state.repair_batches.append(batch)
                if request_key:
                    state.repair_requests[request_key] = batch.id
                state = await self.save_repair(state, module_ids)
                batch = state.repair_batches[-1]
            elif request_key and request_key not in state.repair_requests:
                state.repair_requests[request_key] = batch.id
                state = await self.save(state)
            assert batch is not None
            strategy_instruction = (
                "Required outcomes have not improved for two checks. Reassess the method or "
                "architecture instead of repeating local edits. Preserve the task contract, "
                "original ownership and permission boundaries."
            )
            for owner in sorted(str(value) for value in owners):
                assert batch is not None
                if owner in batch.dispatched:
                    continue
                if owner in main_owners:
                    activate_owner_repair(state, batch, owner)
                    state = await self.save(state)
                    batch = next(item for item in state.repair_batches if item.id == batch.id)
                    continue
                task = await self.tasks.repository.get(owner)
                message = "Repair batch " + batch.id + ": " + batch.feedback
                if batch.strategy_adjustment:
                    message += " " + strategy_instruction
                dispatch_batch_id: str = batch.id

                async def mark_dispatched(
                    connection: Any,
                    changed_task: AgentTask,
                    batch_id: str = dispatch_batch_id,
                ) -> None:
                    latest = await load_pipeline(connection, self.development_id)
                    assert latest is not None
                    current_batch = next(
                        item for item in latest.repair_batches if item.id == batch_id
                    )
                    if changed_task.id not in current_batch.dispatched:
                        activate_owner_repair(latest, current_batch, changed_task.id)
                        await save_pipeline(
                            connection, self.development_id, latest, latest.revision
                        )

                if task.status in {"queued", "running"}:
                    from zeekagent.modules.storage.api.agent_task_mailbox import AgentTaskMailbox

                    async with self.database.transaction() as transaction:
                        await AgentTaskMailbox(self.tasks.repository).append(
                            transaction.connection,
                            task,
                            batch.id,
                            message[:32768],
                            expected_revision=task.revision,
                            expected_generation=task.generation,
                            kind="guidance",
                            sender="coordinator",
                        )
                        await mark_dispatched(transaction.connection, task)
                else:
                    await self.tasks.coordinator.reply(
                        owner,
                        task.revision,
                        "resume",
                        message[:32768],
                        mutation=mark_dispatched,
                    )
                state = await self.load()
                assert state is not None
                batch = next(item for item in state.repair_batches if item.id == batch.id)
            return {
                **batch.model_dump(mode="json"),
                **(
                    {"strategy_instruction": strategy_instruction}
                    if batch.strategy_adjustment
                    else {}
                ),
            }

    async def save_repair(
        self, state: ModulePipelineState, module_ids: list[str]
    ) -> ModulePipelineState:
        from zeekagent.modules.agent.internal.runtime.module_pipeline_tools import (
            authorize_repair_dispatch,
        )
        from zeekagent.modules.storage.api.task_constraints import scope_id
        from zeekagent.modules.storage.api.task_scope_admission import scope_lock

        # Freeze user constraints only for budget admission, never while resuming workers.
        async with scope_lock(self.database, scope_id(self.parent.run)):
            await authorize_repair_dispatch(self.parent, self, module_ids)
            from zeekagent.modules.storage.api.repair_budget import reserve_repair

            assert self.parent.configuration.development_id is not None
            async with self.database.transaction() as transaction:
                await reserve_repair(
                    transaction.connection,
                    self.parent.configuration.development_id,
                    "module:" + state.repair_batches[-1].id,
                    state.repair_limit if state.repair_limit is not None else 3,
                )
            return await self.save(state)

    async def completion(self, *, refresh: bool = True) -> dict[str, Any] | None:
        await self.reconcile()
        async with self.lock:
            state = await self.load()
            if state is None:
                return None
            changed = False
            if refresh:
                from zeekagent.modules.agent.internal.runtime.module_pipeline_guard import (
                    invalidate_modules,
                )

                for module in state.plan.modules:
                    delivery = state.deliveries.get(module.id)
                    if (
                        delivery
                        and delivery.status == "accepted"
                        and not await self.delivery_current(state, delivery)
                    ):
                        changed = (
                            invalidate_modules(state, {module.id}, set(module.files)) or changed
                        )
                for scope in state.plan.scopes:
                    record = state.checks.get(scope.id)
                    if record is None or record.status != "passed":
                        continue
                    try:
                        inputs = resolve_scope_inputs(state, scope)
                        valid = inputs.module_versions == record.module_versions
                    except ServiceError:
                        valid = False
                    if "file_digests" in record.snapshot and all(
                        state.deliveries[key].status == "accepted" for key in record.module_versions
                    ):
                        valid = valid and await self.snapshot_current(record.snapshot)
                    if not valid or not await environment_matches(self.parent, record):
                        record.status = "stale"
                        changed = True
                overall = [
                    record
                    for scope in state.plan.scopes
                    if scope.level == "overall"
                    and (record := state.checks.get(scope.id))
                    and record.status == "passed"
                ]
                if overall:
                    snapshot = await PipelineSnapshots(self.parent).capture(fenced=True)
                    for record in overall:
                        if snapshot is None or any(
                            snapshot[key] != record.snapshot[key]
                            for key in ("digest", "capture_config_digest")
                        ):
                            record.status = "stale"
                            changed = True
            if changed:
                state = await self.save(state)
            missing_modules = [
                m.id
                for m in state.plan.modules
                if m.id not in state.deliveries or state.deliveries[m.id].status != "accepted"
            ]
            missing_checks = [
                scope.id
                for scope in state.plan.scopes
                if scope.check.enabled
                and scope.check.required
                and not check_satisfied(state.checks.get(scope.id), scope)
            ]
            from zeekagent.domain.module_goal_progress import goal_repair_progress
            from zeekagent.modules.agent.internal.runtime.task_verification_policy import (
                task_policy,
            )

            stalled_goal = (await task_policy(self.parent)).get(
                "strategy"
            ) == "goal" and goal_repair_progress(state)[1] == "stop"
            return {
                "complete": not missing_modules
                and not missing_checks
                and not any(state.plan.pending_coverage().values()),
                "review_limit": stalled_goal
                or any(
                    (record := state.checks.get(identifier)) is not None and record.policy_blocked
                    for identifier in missing_checks
                ),
                "pending_coverage": state.plan.pending_coverage(),
                "revision": state.revision,
                "modules": missing_modules,
                "checks": missing_checks,
            }

    async def final_summary(self) -> dict[str, Any] | None:
        status = await self.completion()
        if status is None:
            return None
        if not status["complete"]:
            raise conflict(
                "Module, group, or overall evidence remains incomplete; inspect the pipeline."
            )
        state = await self.load()
        assert state is not None
        tasks = {task.id: task for task in await self.tasks.repository.list()}
        goal_checks = [
            scope
            for scope in state.plan.scopes
            if scope.check.enabled and scope.check.required and scope.check.executor != "command"
        ]
        goal_depth = (
            bool(goal_checks)
            and any(scope.level == "overall" for scope in goal_checks)
            and all(
                (task := tasks.get(state.checks[scope.id].task_id or "")) is not None
                and task.verification_strategy == "goal"
                for scope in goal_checks
            )
        )
        return {
            "goal_depth": goal_depth,
            "pipeline_revision": state.revision,
            "required_checks": [
                "module-pipeline:" + scope.id
                for scope in state.plan.scopes
                if scope.check.enabled and scope.check.required
            ],
            "reports": {
                "module-pipeline:" + scope.id: {
                    "report": report.model_dump(mode="json"),
                    "required": scope.check.required,
                    "stale": False,
                    "snapshot": state.checks[scope.id].snapshot,
                    "receipts": state.checks[scope.id].receipts,
                }
                for scope in state.plan.scopes
                if scope.id in state.checks
                and (report := state.checks[scope.id].report) is not None
            },
            "repairs": len(state.repair_batches),
        }

    def summary(self, state: ModulePipelineState) -> dict[str, Any]:
        result = bounded_pipeline_summary(state)
        scopes = {scope.id: scope for scope in state.plan.scopes}
        for row in result["checks"]:
            try:
                resolve_scope_inputs(state, scopes[row["id"]])
            except ServiceError as error:
                row["input_blocker"] = error.message[:512]
        return result
