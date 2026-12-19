"""Expose host directory health and versioned, idle-only workspace reassociation."""

import asyncio
from pathlib import Path
from typing import Literal, cast

from pydantic import JsonValue
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from zeekagent.adapters.engines.langgraph.execution.api.workspace_files import WorkspaceFileService
from zeekagent.adapters.engines.runtime.execution.api.resources import inspect_workspace
from zeekagent.adapters.filesystem.api.workspace_locations import directory_status
from zeekagent.adapters.storage.api.conversation_tables import sessions, workspaces
from zeekagent.adapters.storage.api.job_tables import jobs
from zeekagent.adapters.storage.api.lifecycle_records import (
    invalidate_pages,
    owned_records,
    require_idle,
)
from zeekagent.adapters.storage.api.operation_tables import operations
from zeekagent.adapters.storage.api.resource_records import (
    configuration_event,
    session_record,
    workspace_record,
)
from zeekagent.adapters.storage.api.resource_scope import require_workspace
from zeekagent.adapters.storage.api.transactions import MutationResult, Transaction
from zeekagent.adapters.storage.api.working_copy_tables import working_copies
from zeekagent.adapters.storage.api.workspace_access import workspace_busy
from zeekagent.adapters.storage.api.workspace_profiles import index_aliases
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.working_copies import WorkingCopy
from zeekagent.domain.workspace_locations import WorkspaceAvailability, WorkspaceReassociate


class WorkspaceLocationService:
    def __init__(self, files: WorkspaceFileService) -> None:
        self.files = files
        self.database = files.database

    async def availability(self, identifier: str) -> WorkspaceAvailability:
        async with self.database.engine.connect() as connection:
            row = await require_workspace(connection, identifier)
        return WorkspaceAvailability(
            workspace_id=identifier,
            workspace_version=row["version"],
            root_path=row["canonical_root"],
            status=await directory_status(Path(row["canonical_root"]), row["root_identity"]),
            checked_at=utc_now(),
        )

    async def reassociate(
        self, identifier: str, body: WorkspaceReassociate, version: int, key: str
    ) -> MutationResult:
        prepared: tuple[Path, Literal["git", "none"], dict[str, JsonValue]] | None = None

        async def prepare() -> None:
            nonlocal prepared
            async with self.database.engine.connect() as connection:
                row = await require_workspace(connection, identifier)
                if row["version"] != version:
                    raise ServiceError(
                        ErrorCode.VERSION_CONFLICT, "The workspace version changed.", 412
                    )
            prepared = await asyncio.to_thread(inspect_workspace, body.root_path)
            path = prepared[0]
            data = self.files.settings.data_dir.resolve()
            if (
                data.is_relative_to(path)
                or path.is_relative_to(data / "workspaces")
                or path.is_relative_to(data / "blobs")
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "Choose a directory outside service storage.", 403
                )

        async def change(transaction: Transaction) -> MutationResult:
            row = await require_workspace(transaction.connection, identifier)
            if row["version"] != version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The workspace version changed.", 412
                )
            related = (
                (
                    await transaction.connection.execute(
                        select(sessions).where(sessions.c.workspace_id == identifier)
                    )
                )
                .mappings()
                .all()
            )
            records = await owned_records(transaction, [item["id"] for item in related])
            tree = func.json_tree(jobs.c.payload_json).table_valued("value")
            extra = (
                (
                    await transaction.connection.execute(
                        select(jobs).where(
                            select(tree.c.value).where(tree.c.value == identifier).exists()
                        )
                    )
                )
                .mappings()
                .all()
            )
            records.setdefault(jobs.name, []).extend(dict(item) for item in extra)
            effects = (
                await transaction.connection.execute(
                    select(operations).where(
                        operations.c.job_id.in_([item["id"] for item in extra])
                    )
                )
            ).mappings()
            records.setdefault(operations.name, []).extend(dict(item) for item in effects)
            try:
                require_idle(records)
            except ServiceError as error:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Finish or cancel active work and reconcile uncertain operations "
                    "before changing the workspace directory.",
                    409,
                    details=error.details,
                ) from error
            if await workspace_busy(transaction.connection, identifier):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The workspace is still in use.", 409
                )
            assert prepared is not None
            path, vcs, identity = prepared
            if await directory_status(path, cast(dict[str, int], identity)) != "available":
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The selected directory changed or is no longer accessible.",
                    409,
                )
            duplicate = await transaction.connection.scalar(
                select(workspaces.c.id)
                .where(
                    workspaces.c.id != identifier,
                    workspaces.c.deleted_at.is_(None),
                    workspaces.c.root_identity["device"].as_integer() == identity["device"],
                    workspaces.c.root_identity["inode"].as_integer() == identity["inode"],
                )
                .limit(1)
            )
            if duplicate is not None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "This directory is already registered to another workspace.",
                    409,
                )
            now = utc_now()
            reset_profile = {}
            root_changed = row["canonical_root"] != str(path) or row["root_identity"] != identity
            if root_changed and (row["aliases"] or row["description"]):
                await index_aliases(transaction, identifier, [])
                reset_profile = {
                    "aliases": [],
                    "description": "",
                    "profile_modified_at": now.isoformat(),
                }
            try:
                await transaction.update_versioned(
                    workspaces,
                    identifier,
                    version,
                    {
                        "canonical_root": str(path),
                        **reset_profile,
                        "root_identity": identity,
                        "location_epoch": row["location_epoch"] + int(root_changed),
                        "vcs_kind": vcs,
                        "configuration_version": row["configuration_version"] + 1,
                        "updated_at": now.isoformat(),
                    },
                )
            except IntegrityError as error:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "This directory is already registered to another workspace.",
                    409,
                ) from error
            for item in related:
                if item["deleted_at"] is not None:
                    continue
                saved = await transaction.connection.scalar(
                    select(working_copies.c.snapshot_json).where(
                        working_copies.c.id == item["working_copy_id"]
                    )
                )
                if saved is not None:
                    binding = WorkingCopy.model_validate(saved)
                    binding.root_path = str(path)
                    binding.kind = "worktree" if vcs == "git" else "snapshot"
                    binding.version += 1
                    binding.updated_at = now
                    if binding.status != "ready":
                        job = await self.files.jobs.enqueue_in_transaction(
                            transaction,
                            "working_copy",
                            {"working_copy_id": binding.id},
                            recovery_policy="restart",
                        )
                        binding.job_id = str(job.body["job_id"])
                        binding.status = "preparing"
                        binding.diagnostics = []
                    await transaction.update_versioned(
                        working_copies,
                        binding.id,
                        binding.version - 1,
                        {
                            "updated_at": now.isoformat(),
                            "status": binding.status,
                            "job_id": binding.job_id,
                            "snapshot_json": binding.model_dump(mode="json"),
                        },
                    )
                updated = session_record(item).model_copy(
                    update={"version": item["version"] + 1, "updated_at": now}
                )
                await transaction.update_versioned(
                    sessions, item["id"], item["version"], {"updated_at": now.isoformat()}
                )
                await configuration_event(transaction, "session", updated)
            current = workspace_record(await require_workspace(transaction.connection, identifier))
            await invalidate_pages(transaction)
            await configuration_event(transaction, "workspace", current)
            return MutationResult(
                status_code=200,
                body=current.model_dump(mode="json"),
                headers={"ETag": f'"{current.version}"'},
            )

        return await self.database.mutate(
            "POST",
            f"/api/v1/workspaces/{identifier}/reassociate",
            key,
            body.model_dump(mode="json"),
            change,
            prepare=prepare,
            semantic_headers={"If-Match": f'"{version}"'},
        )
