"""Runtime integration of durable file ownership and stable task read inputs."""

from contextlib import nullcontext
from pathlib import Path
from typing import TYPE_CHECKING, Any

from sqlalchemy import delete, insert, select, update
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from zeekagent.adapters.engines.langgraph.agent.internal.planning.development_baseline import (
    exclude_foreign_snapshot,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.engines.runtime.execution.api.task_read_view import TaskReadView
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.api.development_files import reserve_paths
from zeekagent.adapters.storage.api.development_repository import (
    get_development,
    require_execution,
    save,
)
from zeekagent.adapters.storage.api.development_tables import developments
from zeekagent.adapters.storage.api.file_ownership import (
    exact_path,
    has_active_files,
    records,
    require_write,
    root_key,
)
from zeekagent.adapters.storage.api.file_ownership_tables import (
    development_baselines,
    file_ownership,
)
from zeekagent.adapters.storage.api.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.api.operation_tables import operations, retention_pins
from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.file_snapshots import FileManifest, SnapshotBlob
from zeekagent.domain.file_tools import WRITE_TOOLS
from zeekagent.domain.processes import ScopedShellInput
from zeekagent.domain.serialization import content_digest as value_digest
from zeekagent.domain.serialization import new_id, utc_now
from zeekagent.security.collaboration_policy import READ_TOOLS as HELPER_READ_TOOLS
from zeekagent.security.collaboration_policy import (
    check_collaboration_tool,
    workflow_coordination_allowed,
)

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )
    from zeekagent.domain.runs import RunConfiguration


def advertised_task_tool(configuration: "RunConfiguration", name: str) -> bool:
    """Hide tools that the frozen assignment cannot use before the model calls them."""
    if not configuration.task_scope_required or configuration.parent_agent_binding is None:
        return True
    try:
        check_collaboration_tool(configuration, name)
    except ServiceError:
        return False
    return name != "git_log"


async def task_baseline(
    tools: "FileToolMiddleware",
    accepted_task_ids: list[str] | None = None,
    *,
    include_paths: list[str] | None = None,
) -> str:
    """Get the durable initial baseline while holding the shared file lock.

    This baseline deliberately excludes all subsequently started sibling edits.
    Publishing accepted dependency versions is an explicit coordinator operation;
    starting another child never silently snapshots unaccepted workspace content.
    """
    development_id = tools.configuration.development_id
    if development_id is None or tools.files is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "A development workspace is required.", 409
        )
    key = root_key(tools.files.root)
    async with tools.journal.database.engine.connect() as connection:
        development = await connection.scalar(
            select(developments.c.snapshot_json).where(developments.c.id == development_id)
        )
    if development and development.get("baseline_refresh_required"):
        return await rebase_development_baseline(tools)
    async with tools.journal.database.engine.connect() as connection:
        saved = await connection.scalar(
            select(development_baselines.c.snapshot_id).where(
                development_baselines.c.development_id == development_id,
                development_baselines.c.root_key == key,
            )
        )
        if isinstance(saved, str):
            base_id = saved
        else:
            base_id = None
        if base_id is None and await has_active_files(connection, development_id, tools.files.root):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Settle writers before capturing a task baseline.",
                409,
            )
    if base_id is None:
        snapshot = tools.initial_snapshot if not include_paths else None
        snapshot = snapshot or await PipelineSnapshots(tools).capture(
            lock_held=True, include_paths=tuple(include_paths or [])
        )
        if snapshot is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "A stable task baseline is unavailable. Close writable MCP connections "
                "and settle running or unknown file operations before continuing. "
                "Existing files and progress are preserved.",
                409,
                details={"reason": "stable_task_baseline_unavailable"},
            )
        snapshot = await exclude_foreign_snapshot(tools, snapshot)
        base_id = str(snapshot["snapshot_id"])
        async with tools.journal.database.transaction() as transaction:
            await transaction.connection.execute(
                insert(development_baselines).values(
                    development_id=development_id,
                    root_key=key,
                    snapshot_id=base_id,
                )
            )
            await transaction.connection.execute(
                sqlite_insert(retention_pins)
                .values(
                    target_kind="snapshot",
                    target_id=base_id,
                    owner_kind="development",
                    owner_id=development_id,
                    reason="Stable development task read baseline",
                )
                .on_conflict_do_nothing()
            )
        if not accepted_task_ids:
            return base_id
    return await dependency_baseline(
        tools, base_id, accepted_task_ids or [], include_paths=include_paths
    )


async def rebase_development_baseline(tools: "FileToolMiddleware") -> str:
    """Reopen a goal on current bytes without restoring its historical workspace."""
    assert tools.files is not None and tools.configuration.development_id is not None
    development_id, root = tools.configuration.development_id, tools.files.root
    key = root_key(root)
    async with tools.journal.database.transaction() as transaction:
        ownership = await records(transaction.connection, development_id, root)
        if any(row["active"] for row in ownership):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Settle all developers before rebuilding the task baseline.",
                409,
            )
        await reserve_paths(
            transaction.connection,
            development_id,
            root,
            [row["path_key"] for row in ownership],
            "main",
        )
    current = await PipelineSnapshots(tools).capture(lock_held=True)
    if current is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "A current task baseline is required.", 409
        )
    current = await exclude_foreign_snapshot(tools, current)
    snapshot_id = str(current["snapshot_id"])
    manifest = await PipelineSnapshots(tools).manifest(current)
    digests = {entry.path: entry.digest for entry in manifest.files}
    async with tools.journal.database.transaction() as transaction:
        connection = transaction.connection
        await connection.execute(
            delete(development_baselines).where(
                development_baselines.c.development_id == development_id,
                development_baselines.c.root_key == key,
            )
        )
        await connection.execute(
            insert(development_baselines).values(
                development_id=development_id, root_key=key, snapshot_id=snapshot_id
            )
        )
        found = await connection.scalar(
            select(retention_pins.c.target_id).where(
                retention_pins.c.target_kind == "snapshot",
                retention_pins.c.target_id == snapshot_id,
                retention_pins.c.owner_kind == "development",
                retention_pins.c.owner_id == development_id,
            )
        )
        if found is None:
            await connection.execute(
                insert(retention_pins).values(
                    target_kind="snapshot",
                    target_id=snapshot_id,
                    owner_kind="development",
                    owner_id=development_id,
                    reason="Current baseline for restored development ownership",
                )
            )
        for row in ownership:
            await connection.execute(
                update(file_ownership)
                .where(
                    file_ownership.c.development_id == development_id,
                    file_ownership.c.root_key == key,
                    file_ownership.c.path_key == row["path_key"],
                )
                .values(settled_digest=digests.get(row["path"]))
            )
        exists = await connection.scalar(
            select(developments.c.id).where(developments.c.id == development_id)
        )
        if exists:
            await save(
                connection,
                await get_development(connection, development_id),
                baseline_refresh_required=False,
            )
    return snapshot_id


async def helper_baseline(tools: "FileToolMiddleware") -> str:
    """Read-only reviewers see current settled code, never an old initial input."""
    if tools.files is None or tools.configuration.development_id is None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "A helper workspace is required.", 409)
    from zeekagent.adapters.engines.langgraph.agent.internal.delivery.command_snapshots import (
        stable_main_snapshot,
    )

    stable = await stable_main_snapshot(tools)
    if stable is not None:
        return str(stable["snapshot_id"])
    async with tools.journal.database.engine.connect() as connection:
        active = await has_active_files(
            connection, tools.configuration.development_id, tools.files.root
        )
    if active:
        return await task_baseline(tools)
    snapshot = await PipelineSnapshots(tools).capture(lock_held=True)
    if snapshot is None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "A helper snapshot is unavailable.", 409)
    return str(snapshot["snapshot_id"])


async def dependency_baseline(
    tools: "FileToolMiddleware",
    base_id: str,
    accepted_task_ids: list[str],
    *,
    include_paths: list[str] | None = None,
) -> str:
    """Overlay only accepted, settled dependencies, never sibling work in progress."""
    assert tools.files is not None and tools.mutations is not None
    assert tools.configuration.development_id is not None
    async with tools.journal.database.engine.connect() as connection:
        ownership = await records(connection, tools.configuration.development_id, tools.files.root)
        selected = [row for row in ownership if row["task_id"] in accepted_task_ids]
        if any(row["active"] for row in selected):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "A dependency still has an active writer.", 409
            )
        saved = await connection.scalar(
            select(file_snapshots.c.snapshot_json).where(
                file_snapshots.c.id == base_id,
            )
        )
    if saved is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The development baseline is missing.", 409
        )
    store = tools.mutations.writes.store
    control = CaptureControl(tools.settings.working_copies.prepare_timeout_seconds)
    current = await PipelineSnapshots(tools).capture(
        lock_held=True, include_paths=tuple(include_paths or [])
    )
    if current is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The current source snapshot is unavailable.", 409
        )
    current_manifest = await PipelineSnapshots(tools).manifest(current)

    def compose() -> tuple[SnapshotBlob, FileManifest]:
        base = store.verify(SnapshotBlob.model_validate(saved["manifest"]))
        original = {entry.path: entry for entry in base.files}
        files = {entry.path: entry for entry in current_manifest.files}
        for row in ownership:
            path = row["path"]
            if row in selected:
                entry = files.get(path)
                if (entry.digest if entry else None) != row["settled_digest"]:
                    raise ServiceError(
                        ErrorCode.MERGE_CONFLICT,
                        "An accepted dependency changed after its task settled.",
                        409,
                    )
            elif row["main_takeover"]:
                continue
            elif path in original:
                files[path] = original[path]
            else:
                files.pop(path, None)
        directories = set(base.directories)
        for path in files:
            parts = path.split("/")
            directories.update("/".join(parts[:index]) for index in range(1, len(parts)))
        reference = store.publish(files.values(), directories=directories)
        return reference, store.verify(reference)

    reference, manifest = await owned_thread(compose, control)
    copy = await tools.copy()
    if copy is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT, "The development workspace is missing.", 409
        )
    identifier = new_id("snapshot")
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
            owner_id=tools.configuration.development_id,
            run_id=tools.run.id,
        )
    return identifier


async def prepare_read_view(tools: "FileToolMiddleware") -> TaskReadView | None:
    configuration = tools.configuration
    if configuration.parent_agent_binding is None or (
        not configuration.task_scope_required and configuration.task_binding is None
    ):
        return None
    if tools.files is None and configuration.task_binding is not None:
        return None
    if (
        configuration.development_id is None
        or configuration.baseline_snapshot_id is None
        or tools.files is None
        or tools.mutations is None
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "A task requires its stable read baseline.", 403
        )
    copy = await tools.copy()
    async with tools.journal.database.engine.connect() as connection:
        saved = await connection.scalar(
            select(file_snapshots.c.snapshot_json).where(
                file_snapshots.c.id == configuration.baseline_snapshot_id,
                file_snapshots.c.workspace_id == (copy.workspace_id if copy else None),
            )
        )
    if saved is None:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The task baseline is not in this workspace.", 403
        )
    store = tools.mutations.writes.store
    reference = SnapshotBlob.model_validate(saved["manifest"])
    control = CaptureControl(tools.settings.working_copies.prepare_timeout_seconds)
    manifest = await owned_thread(lambda: store.verify(reference), control)
    if configuration.task_binding is not None:
        from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_workspace import (
            prepare_task_workspace,
        )

        private_view = await prepare_task_workspace(tools, manifest)
        if tools.instructions is not None:
            tools.instructions.root = private_view.files.root
        return private_view
    workspace = tools.files
    from zeekagent.adapters.engines.langgraph.workflows.workflow_scope import CoordinatorReadView

    view_type = CoordinatorReadView if configuration.workflow_parent else TaskReadView
    view = await owned_thread(
        lambda: view_type(
            workspace,
            store,
            manifest,
            configuration.delegated_write_paths or [],
            control,
        ),
        control,
    )
    try:
        async with tools.file_lock:
            await owned_thread(lambda: view.refresh(control), control)
    except BaseException:
        view.close()
        raise
    if tools.instructions is not None:
        tools.instructions.root = view.files.root
    return view


async def candidate_snapshot(
    tools: "FileToolMiddleware",
    *,
    include_paths: list[str] | None = None,
    lock_held: bool = False,
) -> dict[str, Any]:
    """Freeze validation input with private-view-before-workspace lock ordering."""
    if tools.read_view is None:
        async with nullcontext() if lock_held else tools.file_lock:
            return await _candidate_snapshot(tools, include_paths=include_paths)
    if lock_held:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "A private snapshot must acquire its view lock before the workspace lock.",
            409,
        )
    async with tools.read_view_lock:
        return await _candidate_snapshot(tools, include_paths=include_paths)


async def _candidate_snapshot(
    tools: "FileToolMiddleware", *, include_paths: list[str] | None
) -> dict[str, Any]:
    copy = await tools.copy()
    if copy is None or tools.files is None or tools.mutations is None:
        raise ServiceError(ErrorCode.DEPENDENCY_CONFLICT, "Validation requires a workspace.", 409)
    store = tools.mutations.writes.store
    if tools.read_view is None:
        from zeekagent.adapters.engines.langgraph.agent.internal.delivery.command_snapshots import (
            stable_main_snapshot,
        )

        partial = await stable_main_snapshot(
            tools, include_paths=include_paths, integrated_when_settled=True
        )
        if partial is not None:
            return partial
        snapshot = await PipelineSnapshots(tools).capture(
            lock_held=True, include_paths=tuple(include_paths or ())
        )
        if snapshot is None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "A fixed validation snapshot is unavailable.", 409
            )
        return {
            **snapshot,
            "manifest": await PipelineSnapshots(tools).manifest(snapshot),
            "store": store,
        }
    view = tools.read_view
    control = CaptureControl(tools.settings.working_copies.prepare_timeout_seconds)
    async with tools.file_lock:
        await owned_thread(lambda: view.refresh(control), control)

    def capture() -> tuple[SnapshotBlob, FileManifest]:
        manifest = view.manifest(control)
        return store.publish(manifest.files, directories=manifest.directories), manifest

    reference, manifest = await owned_thread(capture, control)
    identifier = new_id("snapshot")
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
            owner_kind="run",
            owner_id=tools.run.id,
            run_id=tools.run.id,
        )
    return {
        "snapshot_id": identifier,
        "digest": reference.digest,
        "capture_config_digest": value_digest(
            {
                "task_id": tools.configuration.delegation_task_id,
                "baseline_snapshot_id": tools.configuration.baseline_snapshot_id,
                "view": "stable_baseline_and_owned_files",
            }
        ),
        "manifest": manifest,
        "store": store,
    }


async def authorize_task_tool(
    tools: "FileToolMiddleware",
    name: str,
    arguments: dict[str, Any],
    *,
    admitted_effect: bool = False,
    publication_owner: Any = None,
) -> None:
    configuration = tools.configuration
    from zeekagent.adapters.engines.langgraph.workflows.workflow_scope import guard_node_effect

    guard_node_effect(tools, name, arguments)
    if configuration.task_binding is not None:
        from zeekagent.security.task_read_scope import require_task_read

        require_task_read(configuration.task_binding, name, arguments)

    scoped_command = (
        name == "run_shell"
        and arguments.get("write_paths") is not None
        and ScopedShellInput.model_validate(arguments).write_paths is not None
    )
    replay = await completed_shell_call(tools, arguments) if name == "run_shell" else False
    opaque = name in {"run_shell", "git_commit", "git_push", "git_pull"} or name in getattr(
        tools, "mcp_bindings", {}
    )
    if not configuration.task_scope_required and configuration.task_binding is None:
        files = getattr(tools, "files", None)
        if files is not None and (name in WRITE_TOOLS or opaque) and not replay:
            path = arguments.get("path", ".")
            if name in WRITE_TOOLS and (not isinstance(path, str) or Path(path).is_absolute()):
                return
            key = (
                "."
                if opaque
                else (
                    files.target(path).relative_to(files.root).as_posix()
                    if name == "delete_directory"
                    else exact_path(files.root, path)
                )
            )
            async with tools.journal.database.transaction() as transaction:
                await reserve_paths(
                    transaction.connection,
                    "run:" + tools.run.id,
                    files.root,
                    [key],
                    "none",
                )
        return
    admitted_id: str | None = getattr(configuration, "development_id", None)
    execution_epoch: int | None = getattr(configuration, "development_epoch", None)
    if admitted_id is not None and execution_epoch is not None:
        async with tools.journal.database.engine.connect() as connection:
            await require_execution(
                connection,
                admitted_id,
                tools.run.id,
                execution_epoch,
            )
    if name in WRITE_TOOLS:
        path = arguments.get("path")
        if not isinstance(path, str) or not path:
            raise ServiceError(ErrorCode.INVALID_REQUEST, "A nonempty file path is required.", 422)
    if (
        publication_owner is None
        and not admitted_effect
        and not replay
        and name in {*WRITE_TOOLS, "run_shell"}
    ):
        active_call = tools.active_call.get()
        previous = (
            await tools.processes.operations.find_run_operation(
                tools.run.id, active_call.logical_key
            )
            if active_call is not None
            else None
        )
        completed = previous is not None and previous.status == "succeeded"
        if not completed:
            from .module_pipeline_guard import (
                authorize_module_write,
            )

            paths = (
                arguments.get("write_paths") if name == "run_shell" else [str(arguments["path"])]
            )
            await authorize_module_write(tools, paths if paths is not None else ["."])
    child = configuration.parent_agent_binding is not None
    if child:
        safe = set(HELPER_READ_TOOLS) - {"git_log"}
        if workflow_coordination_allowed(configuration, name):
            safe.add(name)
        if configuration.task_scope_required:
            safe.update({"write_file", "edit_file", "delete_file"})
        if name not in safe:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "This helper cannot run tools that bypass task file isolation.",
                403,
            )
        if (
            name in WRITE_TOOLS
            and configuration.delegation_task_id is None
            and not (configuration.workflow_parent and configuration.execution_scope_id)
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Writable helpers require an admitted development task.",
                403,
            )
        if name in {"read_file", "list_directory", "search_files", "search_content", *WRITE_TOOLS}:
            path = arguments.get("path", ".")
            skill_read = (
                name == "read_file" and isinstance(path, str) and path.startswith("skill://")
            )
            if not isinstance(path, str) or (tools.files is None and not skill_read):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "Task file tools require relative paths in the stable workspace view.",
                    403,
                )
            if not skill_read:
                assert tools.files is not None
                tools.files.target(path)
    development_id = configuration.development_id
    if child and configuration.delegation_task_id is not None:
        async with tools.journal.database.engine.connect() as connection:
            task = await connection.scalar(
                select(agent_tasks.c.snapshot_json).where(
                    agent_tasks.c.id == configuration.delegation_task_id,
                    agent_tasks.c.development_id == development_id,
                )
            )
        if (
            task is None
            or task.get("status") != "running"
            or task.get("execution_epoch") != configuration.delegation_epoch
            or task.get("invocation_id") != tools.observer.invocation_id
            or task.get("run_id") != tools.run.id
            or task.get("generation") != tools.run.generation
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The delegated execution attempt is no longer active.",
                403,
            )
    if development_id is None or tools.files is None:
        if name in WRITE_TOOLS and child:
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "A task file lease is required.", 403)
        return
    # The live permit above covers non-mutating checks. Only file reservations
    # need writer order and a second permit check inside the same transaction.
    if name not in WRITE_TOOLS and (child or replay or not opaque):
        return
    async with tools.journal.database.transaction() as transaction:
        connection = transaction.connection
        if execution_epoch is not None:
            await require_execution(connection, development_id, tools.run.id, execution_epoch)
        if name in WRITE_TOOLS:
            if publication_owner is not None:
                from zeekagent.domain.agent_tasks import AgentTask

                owner = AgentTask.model_validate(publication_owner)
                saved = await connection.scalar(
                    select(agent_tasks.c.snapshot_json).where(
                        agent_tasks.c.id == owner.id,
                        agent_tasks.c.development_id == development_id,
                    )
                )
                owned = [
                    row
                    for row in await records(connection, development_id, tools.files.root)
                    if row["task_id"] == owner.id and row["path"] == arguments["path"]
                ]
                if (
                    saved is None
                    or saved["execution_epoch"] != owner.execution_epoch
                    or saved["status"] in {"unknown", "cancelling"}
                    or owner.contract.purpose != "implementation"
                    or arguments["path"] not in owner.contract.writable_paths
                    or len(owned) != 1
                    or owned[0]["main_takeover"]
                    or owned[0]["epoch"] != owner.execution_epoch
                ):
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "The original task no longer owns this publication.",
                        403,
                    )
            elif tools.external_writes.handles(name, arguments):
                if await has_active_files(connection, development_id, tools.files.root):
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "Settle developer tasks before external file effects.",
                        403,
                    )
                await reserve_paths(connection, development_id, tools.files.root, ["."], "main")
            else:
                await require_write(
                    connection,
                    development_id,
                    tools.files.root,
                    arguments["path"],
                    task_id=configuration.delegation_task_id,
                    invocation_id=tools.observer.invocation_id,
                    epoch=configuration.delegation_epoch,
                    recursive=name == "delete_directory",
                    coordinator_scope_id=configuration.execution_scope_id
                    if configuration.workflow_parent
                    else None,
                )
        elif scoped_command:
            # Publication checks every exact claim again before applying any files.
            for path in arguments["write_paths"]:
                await require_write(
                    connection,
                    development_id,
                    tools.files.root,
                    path,
                    task_id=None,
                    invocation_id=tools.observer.invocation_id,
                    epoch=None,
                )
        else:
            if await has_active_files(connection, development_id, tools.files.root):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "Settle active developer tasks before executing unrestricted effects.",
                    403,
                )
            if name != "run_workflow":
                owned = await records(connection, development_id, tools.files.root)
                from ....verification.verification_command_scope import (
                    owns_verification_window,
                )

                coordinated_check = name == "run_shell" and owns_verification_window(tools)
                if not coordinated_check and any(not row["main_takeover"] for row in owned):
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "Use isolated validation or the original developer "
                        "for effects on owned files.",
                        403,
                    )
                await reserve_paths(connection, development_id, tools.files.root, ["."], "main")


async def completed_shell_call(tools: "FileToolMiddleware", arguments: dict[str, Any]) -> bool:
    """Receipt replay creates no writer; ShellTools still validates the exact request digest."""
    context = getattr(tools, "active_call", None)
    call = context.get() if context is not None else None
    if call is None:
        return False
    async with tools.journal.database.engine.connect() as connection:
        saved = await connection.scalar(
            select(operations.c.snapshot_json).where(
                operations.c.owner_key == "run:" + tools.run.id,
                operations.c.logical_key == call.logical_key,
                operations.c.status == "succeeded",
            )
        )
    if not isinstance(saved, dict):
        return False
    action = saved.get("normalized_action", {})
    return (
        action.get("tool") == "run_shell"
        and action.get("arguments")
        == ScopedShellInput.model_validate(arguments).model_dump(mode="json")
        and saved.get("generation") == tools.run.generation
        and saved.get("invocation_id") == tools.observer.invocation_id
    )
