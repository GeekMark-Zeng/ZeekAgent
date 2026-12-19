"""Enforce module contracts without replacing the existing file ownership checks."""

from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.api.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.api.file_ownership import exact_path, records
from zeekagent.adapters.storage.api.module_pipeline import load_pipeline, save_pipeline
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.module_pipeline import ModulePlan
from zeekagent.domain.module_pipeline_state import ModulePipelineState
from zeekagent.security.module_scope_inputs import prerequisite_ids

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


def _denied(message: str) -> ServiceError:
    return ServiceError(ErrorCode.PERMISSION_DENIED, message, 403)


def _owner_modules(state: ModulePipelineState, owner_key: str) -> list[ModulePlan]:
    return [module for module in state.plan.modules if module.owner_key == owner_key]


async def admit_module_owner(connection: AsyncConnection, task: AgentTask) -> None:
    """Bind a plan owner once in the same transaction that admits the task."""
    state = await load_pipeline(connection, task.development_id)
    if state is None:
        return
    owner_key = task.contract.owner_key
    if not task.contract.writable_paths:
        if owner_key is not None:
            raise _denied("Read-only experts cannot bind a module file owner.")
        return
    if task.contract.purpose != "implementation" or owner_key is None or owner_key == "main":
        raise _denied("Developer writes require an approved non-main module owner key.")
    modules = _owner_modules(state, owner_key)
    expected_files = {path for module in modules for path in module.files}
    if not modules or set(task.contract.writable_paths) != expected_files:
        raise _denied("The assignment must claim exactly its approved owner's module files.")
    previous = state.owners.get(owner_key)
    if previous is not None and previous != task.id:
        raise _denied("A module owner cannot be replaced by another developer task.")
    if any(key != owner_key and value == task.id for key, value in state.owners.items()):
        raise _denied("A developer task cannot bind multiple module owner keys.")
    if previous is None:
        state.owners[owner_key] = task.id
        await save_pipeline(connection, task.development_id, state, state.revision)


def _dependencies_accepted(state: ModulePipelineState, module: ModulePlan) -> bool:
    prerequisites = prerequisite_ids(state, [module.id])
    if not all(
        identifier in state.deliveries and state.deliveries[identifier].status == "accepted"
        for identifier in prerequisites
    ):
        return False
    return all(
        state.deliveries[identifier].dependency_versions.get(dependency)
        == state.deliveries[dependency].version
        for identifier in prerequisites
        for dependency in prerequisite_ids(state, [identifier])
    )


async def module_task_ready(connection: AsyncConnection, task: AgentTask) -> bool:
    """An owner can run a ready delivery unit without awaiting its later units."""
    state = await load_pipeline(connection, task.development_id)
    owner_key = task.contract.owner_key
    if state is None or owner_key is None:
        return True
    if state.owners.get(owner_key) != task.id:
        return False
    return any(
        (module.id not in state.deliveries or state.deliveries[module.id].status != "accepted")
        and _dependencies_accepted(state, module)
        for module in _owner_modules(state, owner_key)
    )


async def require_owner_deliveries(connection: AsyncConnection, task: AgentTask) -> None:
    """Whole-task acceptance never substitutes for acceptance of each delivery."""
    state = await load_pipeline(connection, task.development_id)
    owner_key = task.contract.owner_key
    if state is None or not task.contract.writable_paths:
        return
    if owner_key is None or state.owners.get(owner_key) != task.id:
        raise _denied("The developer task is not bound to its approved module owner.")
    modules = _owner_modules(state, owner_key)
    pending = [
        module.id
        for module in modules
        if module.id not in state.deliveries or state.deliveries[module.id].status != "accepted"
    ]
    if pending:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "Accept all of the owner's module deliveries before accepting its task.",
            409,
            details={"module_ids": [identifier for identifier in pending]},
        )


def _repair_admitted(state: ModulePipelineState, module_id: str, original_owner: str) -> bool:
    scopes = {scope.id: scope for scope in state.plan.scopes}
    for scope_id, check in state.checks.items():
        scope = scopes[scope_id]
        failed = check.status == "failed" or (
            check.status == "stale" and check.report is not None and check.report.status == "failed"
        )
        if not (
            failed
            and scope.check.required
            and scope.check.enabled
            and (module_id in scope.module_ids or module_id in check.module_versions)
        ):
            continue
        if not any(
            module_id in batch.module_ids
            and scope_id in batch.scope_ids
            and batch.check_fingerprints.get(scope_id) == check.fingerprint
            and original_owner in batch.dispatched
            for batch in state.repair_batches
        ):
            return False
    return True


def _inputs_current(state: ModulePipelineState, module: ModulePlan, task: AgentTask | None) -> bool:
    modules = {item.id: item for item in state.plan.modules}
    if not _dependencies_accepted(state, module):
        return False
    if task is None:
        return True
    return all(
        modules[identifier].owner_key == module.owner_key
        or task.module_inputs.get(identifier) == state.deliveries[identifier].version
        for identifier in prerequisite_ids(state, [module.id])
    )


def invalidate_modules(state: ModulePipelineState, touched: set[str], paths: set[str]) -> bool:
    """Stale affected current evidence while retaining immutable reports and receipts."""
    paths = {path.casefold() for path in paths}
    affected = set(touched)
    affected.update(
        module.id for module in state.plan.modules if prerequisite_ids(state, [module.id]) & touched
    )
    changed = False
    for module_id in affected:
        delivery = state.deliveries.get(module_id)
        if delivery is not None and delivery.status != "stale":
            delivery.status = "stale"
            changed = True
    for scope in state.plan.scopes:
        record = state.checks.get(scope.id)
        if record is None or record.status == "stale":
            continue
        if (
            set(scope.module_ids) & affected
            or set(record.module_versions) & affected
            or {path.casefold() for path in scope.input_paths} & paths
        ):
            record.status = "stale"
            changed = True
    return changed


async def authorize_module_write(tools: "FileToolMiddleware", paths: list[str]) -> None:
    """Call under the shared file lock, outside other transactions, before new effects."""
    development_id = tools.configuration.development_id
    if development_id is None or tools.files is None or not paths:
        return
    async with tools.journal.database.transaction() as transaction:
        connection = transaction.connection
        state = await load_pipeline(connection, development_id)
        if state is None:
            return
        task_id = tools.configuration.delegation_task_id
        task: AgentTask | None = None
        if task_id is not None:
            value = await connection.scalar(
                select(agent_tasks.c.snapshot_json).where(
                    agent_tasks.c.id == task_id,
                    agent_tasks.c.development_id == development_id,
                )
            )
            if value is None:
                raise _denied("The module writer task is unavailable.")
            task = AgentTask.model_validate(value)
        ownership = await records(connection, development_id, tools.files.root)
        inherited_main_paths = {
            row["path_key"].casefold(): row["task_id"]
            for row in ownership
            if not row["active"] and (row["main_takeover"])
        }
        normalized_paths = {exact_path(tools.files.root, path).casefold() for path in paths}
        touched: set[str] = set()
        for path in normalized_paths:
            modules = [
                module
                for module in state.plan.modules
                if path in {item.casefold() for item in module.files}
            ]
            if not modules:
                raise _denied("The write path is outside the approved module plan.")
            eligible = False
            for module in modules:
                original_owner = (
                    "main" if module.owner_key == "main" else state.owners.get(module.owner_key)
                )
                owns_path = (
                    task is not None
                    and task.contract.owner_key == module.owner_key
                    and original_owner == task.id
                ) or (
                    task is None
                    and (
                        module.owner_key == "main"
                        or (
                            original_owner is not None
                            and inherited_main_paths.get(path) == original_owner
                        )
                    )
                )
                if not owns_path:
                    raise _denied("A module write cannot change its original file owner.")
                if original_owner is None or not _repair_admitted(state, module.id, original_owner):
                    raise _denied(
                        "A failed required check needs admitted original-owner repair dispatch."
                    )
                if _inputs_current(state, module, task):
                    eligible = True
                touched.add(module.id)
            if not eligible:
                raise _denied(
                    "Module dependencies, bound input versions, or admitted repair dispatch "
                    "do not allow this write."
                )
        if invalidate_modules(state, touched, normalized_paths):
            await save_pipeline(connection, development_id, state, state.revision)
