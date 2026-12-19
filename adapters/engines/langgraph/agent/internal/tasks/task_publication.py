"""Freeze task deliveries and integrate exact source changes through the shared CAS engine."""

from typing import TYPE_CHECKING, Any

from sqlalchemy import select, update

from zeekagent.adapters.engines.langgraph.agent.internal.delivery.change_publication import (
    load_manifests,
    publish_frozen_changes,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_workspace import (
    candidate_manifest,
    candidate_operations,
)
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.file_ownership import records
from zeekagent.adapters.storage.api.file_ownership_tables import file_ownership
from zeekagent.adapters.storage.api.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.agent_tasks import AgentTask
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.operations import ExecutionContext, Operation
from zeekagent.domain.publication_receipts import publication_receipt
from zeekagent.domain.serialization import content_digest, utc_now

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


async def snapshot_reference(tools: "FileToolMiddleware", identifier: str) -> dict[str, Any]:
    async with tools.journal.database.engine.connect() as connection:
        saved = await connection.scalar(
            select(file_snapshots.c.snapshot_json).where(
                file_snapshots.c.id == identifier,
                file_snapshots.c.workspace_id == tools.configuration.workspace_id,
            )
        )
    if saved is None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The task snapshot is unavailable.", 409)
    return {"snapshot_id": identifier, "digest": saved["manifest"]["digest"]}


async def freeze_delivery(tools: "FileToolMiddleware", task: AgentTask) -> dict[str, Any]:
    if task.baseline_snapshot_id is None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "The task has no fixed candidate.", 409)
    copy = await tools.copy()
    assert copy is not None and tools.mutations is not None
    baseline = await PipelineSnapshots(tools).manifest(
        await snapshot_reference(tools, task.baseline_snapshot_id)
    )
    manifest = await candidate_manifest(tools, task, baseline)
    store = tools.mutations.writes.store
    reference = await owned_thread(
        lambda: store.publish(manifest.files, directories=manifest.directories),
        CaptureControl(tools.settings.working_copies.prepare_timeout_seconds),
    )
    identifier = "snapshot_" + content_digest(
        {"task_id": task.id, "baseline": task.baseline_snapshot_id, "manifest": reference.digest}
    ).removeprefix("sha256:")
    async with tools.journal.database.transaction() as transaction:
        await publish_snapshot(
            transaction,
            identifier=identifier,
            workspace_id=copy.workspace_id,
            session_id=copy.session_id,
            job_id=None,
            reference=reference,
            manifest=manifest,
            captured_at=utc_now(),
            owner_kind="development",
            owner_id=task.development_id,
            run_id=tools.run.id,
        )
    snapshot = {"snapshot_id": identifier, "digest": reference.digest}
    indexed = {entry.path: entry.digest for entry in manifest.files}
    _, capture_policy = await PipelineSnapshots(tools).capture_configuration(copy.workspace_id)
    return {
        **snapshot,
        "capture_config_digest": capture_policy,
        "file_digests": {path: indexed.get(path) for path in task.contract.writable_paths},
        "file_versions": [
            {"path": path, "digest": indexed.get(path)} for path in task.contract.writable_paths
        ],
    }


async def record_published_files(
    tools: "FileToolMiddleware", task: AgentTask, manifest: FileManifest, paths: list[str]
) -> None:
    """Record confirmed outputs without transferring ownership or reviving a worker."""
    assert tools.files is not None
    expected = {entry.path: entry.digest for entry in manifest.files}
    async with tools.file_lock, tools.journal.database.transaction() as transaction:
        owned = {
            row["path"]: row
            for row in await records(transaction.connection, task.development_id, tools.files.root)
            if row["task_id"] == task.id
        }
        if any(path not in owned or owned[path]["epoch"] != task.execution_epoch for path in paths):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "The task owner changed while confirming its publication.",
                409,
            )

        for path in paths:
            await transaction.connection.execute(
                update(file_ownership)
                .where(
                    file_ownership.c.development_id == task.development_id,
                    file_ownership.c.task_id == task.id,
                    file_ownership.c.path_key == owned[path]["path_key"],
                )
                .values(settled_digest=expected.get(path))
            )


async def require_dependency_inputs(
    tools: "FileToolMiddleware", task: AgentTask, manifest: FileManifest
) -> None:
    """Reject candidate output computed from superseded accepted task dependencies."""
    if not task.contract.depends_on:
        return
    from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
    from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
    from zeekagent.adapters.storage.api.agent_task_repository import AgentTaskRepository
    from zeekagent.ports.api.blob_identity import content_digest as bytes_digest

    assert tools.files is not None
    repository = AgentTaskRepository(tools.journal.database, task.development_id)
    tasks = {item.id: item for item in await repository.list()}
    required: set[str] = set()

    def visit(identifier: str) -> None:
        if identifier in required:
            return
        dependency = tasks.get(identifier)
        if dependency is None or dependency.status != "accepted":
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "A task dependency is no longer accepted.", 409
            )
        required.add(identifier)
        for parent in dependency.contract.depends_on:
            visit(parent)

    for identifier in task.contract.depends_on:
        visit(identifier)
    async with tools.journal.database.engine.connect() as connection:
        owned = [
            row
            for row in await records(connection, task.development_id, tools.files.root)
            if row["task_id"] in required
        ]
    captured = {entry.path: entry.digest for entry in manifest.files}
    files = tools.files
    control = CaptureControl(tools.settings.working_copies.prepare_timeout_seconds)

    def check() -> None:
        for row in owned:
            path = row["path"]
            current = (
                bytes_digest(files.bytes(path, control)) if files.target(path).exists() else None
            )
            if (
                row["active"]
                or captured.get(path) != row["settled_digest"]
                or current != row["settled_digest"]
            ):
                raise ServiceError(
                    ErrorCode.MERGE_CONFLICT,
                    "An accepted task dependency changed before publication.",
                    409,
                )

    await owned_thread(check, control)


async def publish_task_changes(
    tools: "FileToolMiddleware",
    task: AgentTask,
    snapshot: dict[str, Any],
    paths: list[str],
    *,
    expected_revision: int | None = None,
    decision: str | None = None,
) -> dict[str, Any]:
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_publication_fence import (
        publication_decision,
        require_decision,
    )

    intent = publication_decision(task, snapshot, expected_revision, decision)
    await require_decision(tools, task, intent)
    if (
        tools.configuration.parent_agent_binding is not None
        or task.contract.purpose != "implementation"
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "Only the main owner may integrate task changes.", 403
        )
    if not set(paths) <= set(task.contract.writable_paths):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The publication exceeds the task's exact files.", 403
        )
    copy = await tools.copy()
    if copy is None or task.baseline_snapshot_id is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The publication has no admitted baseline.", 409
        )
    # Each file starts at the last confirmed publication from this owner, or its original
    # fixed input. This supports module delivery and later repairs without replacing siblings.
    before = await snapshot_reference(tools, task.baseline_snapshot_id)
    before_manifest, after_manifest = await load_manifests(tools, copy, before, snapshot)
    await require_candidate_baseline(tools, task, before_manifest, after_manifest, paths)
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.module_snapshots import (
        compose_file_sources,
        project_snapshot,
    )

    after = await project_snapshot(tools, snapshot, paths)
    key = (
        "task-publication:"
        + task.id
        + ":"
        + content_digest(
            {
                "snapshot": after["snapshot_id"],
                "paths": list(paths),
                **({"decision": intent} if intent else {}),
            }
        )
    )
    async with tools.journal.database.engine.connect() as connection:
        previous = await connection.scalar(
            select(operations.c.snapshot_json).where(
                operations.c.logical_key == key,
                operations.c.snapshot_json["execution_context"]["working_copy_id"].as_string()
                == copy.id,
            )
        )
        if previous is not None:
            operation = Operation.model_validate(previous)
            if operation.status == "succeeded":
                await require_decision(tools, task, intent)
                await record_published_files(tools, task, after_manifest, paths)
                return publication_receipt(operation.result, operation)
            if operation.status in {"running", "unknown"}:
                raise ServiceError(
                    ErrorCode.OPERATION_RESULT_UNKNOWN,
                    "Reconcile the original publication without replaying it.",
                    409,
                    details={"operation_id": operation.id, "recovery_required": True},
                )
        publications = list(
            await connection.scalars(
                select(operations.c.snapshot_json)
                .where(
                    operations.c.snapshot_json["normalized_action"]["tool"].as_string()
                    == "apply_task_changes",
                    operations.c.snapshot_json["normalized_action"]["source_task_id"].as_string()
                    == task.id,
                    operations.c.status == "succeeded",
                )
                .order_by(operations.c.snapshot_json["created_at"].as_string())
            )
        )
    if publications:
        components = []
        for row in publications:
            action = row["normalized_action"]
            overlap = sorted(set(paths) & set(action["write_paths"]))
            if overlap:
                reference = await snapshot_reference(tools, action["after_snapshot_id"])
                components.append((await project_snapshot(tools, reference, overlap), overlap))
        if components:
            # Composition rejects contradictory overlays. Select only the most recent
            # receipt for each path before composing the expected base.
            selected = {}
            for reference, claimed in components:
                for path in claimed:
                    selected[path] = reference
            retained = []
            for path in paths:
                reference = selected.get(path, before)
                retained.append((await project_snapshot(tools, reference, [path]), [path]))
            before = await compose_file_sources(tools, retained)
    before = await project_snapshot(tools, before, paths)
    source: dict[str, Any] = {"source_task_id": task.id, "source_epoch": task.execution_epoch}
    if intent:
        source["decision"] = intent

    async def authorize_file(path: str) -> None:
        await require_decision(tools, task, intent)
        # Parent directories are structural consequences of an already admitted exact file.
        if path not in paths:
            return
        entry = next((entry for entry in after_manifest.files if entry.path == path), None)
        await tools.authorize(
            "write_file" if entry is not None else "delete_file",
            {"path": path},
            publication_owner=task.model_dump(mode="json"),
        )

    async def authorize() -> None:
        from zeekagent.adapters.engines.langgraph.agent.internal.planning.steering_tasks import (
            require_current_assignment,
        )

        from ..delivery.command_publication import (
            _require_module_inputs,
        )

        await require_decision(tools, task, intent)
        async with tools.journal.database.engine.connect() as connection:
            from zeekagent.adapters.storage.api.agent_task_repository import AgentTaskRepository

            current_task = await AgentTaskRepository(
                tools.journal.database, task.development_id
            ).get(task.id)
            await require_current_assignment(connection, current_task)

        await require_dependency_inputs(tools, task, after_manifest)
        await _require_module_inputs(tools, after_manifest, paths)
        for path in paths:
            await authorize_file(path)

    result = await publish_frozen_changes(
        tools,
        copy,
        before,
        after,
        paths,
        source,
        key,
        authorize,
        publication_tool="apply_task_changes",
        authorize_item=authorize_file,
        execution_context=ExecutionContext(
            mode=tools.configuration.execution_mode, working_copy_id=copy.id
        ),
    )
    await record_published_files(tools, task, after_manifest, paths)
    return result


async def require_candidate_baseline(
    tools: "FileToolMiddleware",
    task: AgentTask,
    current: FileManifest,
    after: FileManifest,
    paths: list[str],
) -> None:
    """Retain drafts across rebases without silently overwriting newer primary work."""
    edits = await candidate_operations(tools, task.id)
    latest: dict[str, dict[str, Any]] = {}
    for row in edits:
        action = row["normalized_action"]
        latest.setdefault(action["arguments"]["path"], action)
    current_files = {entry.path: entry.digest for entry in current.files}
    produced = {entry.path: entry.digest for entry in after.files}
    for path in paths:
        action = latest.get(path)
        if action is None or produced.get(path) == current_files.get(path):
            continue
        origin_id = action.get("task_baseline_snapshot_id")
        if origin_id == task.baseline_snapshot_id:
            continue
        if not isinstance(origin_id, str):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The candidate input provenance is missing.", 409
            )
        original = await PipelineSnapshots(tools).manifest(
            await snapshot_reference(tools, origin_id)
        )
        old = next((entry.digest for entry in original.files if entry.path == path), None)
        if old != current_files.get(path):
            raise ServiceError(
                ErrorCode.MERGE_CONFLICT,
                "Retained candidate changes conflict with the refreshed task input. Resume the "
                "original owner to inspect the baseline diff and resolve the affected file.",
                409,
                details={"task_id": task.id, "path": path, "reason": "candidate_base_changed"},
            )
