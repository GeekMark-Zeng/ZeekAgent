"""Compose workflow inputs from immutable admitted and accepted file versions."""

from typing import TYPE_CHECKING, Any

from sqlalchemy import update

from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.execution.api.working_copies import owned_thread
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.storage.api.execution import require_running
from zeekagent.adapters.storage.api.execution_repository import get_invocation
from zeekagent.adapters.storage.api.execution_tables import invocations
from zeekagent.adapters.storage.api.file_snapshot_records import publish_snapshot
from zeekagent.adapters.storage.api.run_repository import run_record, run_row
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.execution import Invocation
from zeekagent.domain.file_snapshots import FileManifest
from zeekagent.domain.serialization import content_digest, utc_now

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncConnection

    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


async def require_current(parent: "FileToolMiddleware", connection: "AsyncConnection") -> None:
    current = run_record(await run_row(connection, parent.run.id))
    require_running(current, parent.run.generation)


async def save_view(
    connection: "AsyncConnection", invocation: Invocation, **values: Any
) -> Invocation:
    saved = invocation.model_copy(
        update={**values, "version": invocation.version + 1, "updated_at": utc_now()}
    )
    await connection.execute(
        update(invocations)
        .where(invocations.c.id == saved.id)
        .values(
            snapshot_json=saved.model_dump(mode="json"),
            version=saved.version,
            updated_at=saved.updated_at.isoformat(),
        )
    )
    return saved


async def admitted_input(parent: "FileToolMiddleware", invocation: Invocation) -> str:
    """Freeze once, then inherit the accepted head instead of scanning sibling writes."""
    await parent.check_generation()
    async with parent.file_lock:
        async with parent.journal.database.engine.connect() as connection:
            owner = await get_invocation(connection, parent.observer.invocation_id)
            current = await get_invocation(connection, invocation.id)
        if current.input_snapshot_id is not None:
            return current.input_snapshot_id
        initial = owner.input_snapshot_id or parent.configuration.baseline_snapshot_id
        if initial is None:
            from zeekagent.adapters.engines.langgraph.agent.internal.tasks.task_file_policy import (
                helper_baseline,
            )

            initial = await helper_baseline(parent)
        async with parent.journal.database.transaction() as transaction:
            await require_current(parent, transaction.connection)
            owner = await get_invocation(transaction.connection, owner.id)
            current = await get_invocation(transaction.connection, invocation.id)
            if current.input_snapshot_id is not None:
                return current.input_snapshot_id
            if owner.input_snapshot_id is None:
                owner = await save_view(transaction.connection, owner, input_snapshot_id=initial)
            selected = owner.output_snapshot_id or owner.input_snapshot_id
            assert selected is not None
            await save_view(transaction.connection, current, input_snapshot_id=selected)
    return selected


async def capture_output(tools: "FileToolMiddleware") -> None:
    if tools.files is None or tools.read_view is None:
        return
    snapshot = await PipelineSnapshots(tools).capture()
    if snapshot is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The node's delivered file view is unavailable; progress is retained.",
            409,
        )
    async with tools.journal.database.transaction() as transaction:
        await require_current(tools, transaction.connection)
        owner = await get_invocation(transaction.connection, tools.observer.invocation_id)
        if owner.output_snapshot_id is None:
            await save_view(
                transaction.connection, owner, output_snapshot_id=snapshot["snapshot_id"]
            )


async def integrate_output(parent: "FileToolMiddleware", identifier: str) -> None:
    """Atomically acknowledge a completed node's delta without rewriting project files."""
    from sqlalchemy import select

    from zeekagent.adapters.storage.api.working_copy_tables import file_snapshots
    from zeekagent.domain.file_snapshots import SnapshotBlob

    if parent.files is None or parent.mutations is None:
        return
    await parent.check_generation()
    async with parent.file_lock:
        async with parent.journal.database.engine.connect() as connection:
            node = await get_invocation(connection, identifier)
            root = await get_invocation(connection, parent.observer.invocation_id)
            if node.output_integrated or node.output_snapshot_id is None:
                return
            if node.parent_id != root.id or node.status != "succeeded":
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "Only a completed owned node can be integrated.",
                    403,
                )
            references = [
                node.input_snapshot_id,
                node.output_snapshot_id,
                root.output_snapshot_id or root.input_snapshot_id,
            ]
            rows: dict[str, Any] = {
                row[0]: row[1]
                for row in await connection.execute(
                    select(file_snapshots.c.id, file_snapshots.c.snapshot_json).where(
                        file_snapshots.c.id.in_(references),
                        file_snapshots.c.workspace_id == parent.configuration.workspace_id,
                    )
                )
            }
        if any(reference is None or reference not in rows for reference in references):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The retained workflow input is missing.", 409
            )
        selected = [reference for reference in references if reference is not None]
        store = parent.mutations.writes.store
        control = CaptureControl(parent.settings.working_copies.prepare_timeout_seconds)

        def compose() -> tuple[SnapshotBlob, FileManifest]:
            manifests = [
                store.verify(SnapshotBlob.model_validate(rows[reference]["manifest"]))
                for reference in selected
            ]
            before, after, head = [{item.path: item for item in value.files} for value in manifests]
            changed = {
                path for path in before.keys() | after.keys() if before.get(path) != after.get(path)
            }
            for path in changed:
                control.check()
                if head.get(path) != before.get(path):
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "Accepted workflow outputs conflict; reconcile the original node versions.",
                        409,
                        details={"reason": "workflow_input_conflict", "path": path},
                    )
                if path in after:
                    head[path] = after[path]
                else:
                    head.pop(path, None)
            manifest = FileManifest(
                files=tuple(sorted(head.values(), key=lambda item: item.path)),
                directories=tuple(
                    sorted(set(manifests[2].directories) | set(manifests[1].directories))
                ),
            )
            return store.publish(manifest.files, directories=manifest.directories), manifest

        reference, manifest = await owned_thread(compose, control)
        snapshot_id = "snapshot_" + content_digest(
            {
                "workflow": root.id,
                "node": node.id,
                "digest": reference.digest,
            }
        ).removeprefix("sha256:")
        copy = await parent.copy()
        assert copy is not None
        async with parent.journal.database.transaction() as transaction:
            await require_current(parent, transaction.connection)
            current = await get_invocation(transaction.connection, node.id)
            current_root = await get_invocation(transaction.connection, root.id)
            if current.output_integrated:
                return
            if current_root.output_snapshot_id != root.output_snapshot_id:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The accepted workflow head changed.", 409
                )
            await publish_snapshot(
                transaction,
                identifier=snapshot_id,
                workspace_id=copy.workspace_id,
                session_id=copy.session_id,
                job_id=None,
                reference=reference,
                manifest=manifest,
                captured_at=utc_now(),
                owner_kind="run",
                owner_id=parent.run.id,
                run_id=parent.run.id,
            )
            await save_view(transaction.connection, current_root, output_snapshot_id=snapshot_id)
            await save_view(transaction.connection, current, output_integrated=True)
