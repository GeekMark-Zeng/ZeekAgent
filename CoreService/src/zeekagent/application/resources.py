"""Workspace and session management with versioned, idempotent persistence."""

import asyncio
import shutil
import subprocess
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Literal

from pydantic import JsonValue
from sqlalchemy import insert, select
from sqlalchemy.engine import RowMapping
from sqlalchemy.exc import IntegrityError

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft, SnapshotPage
from zeekagent.domain.resources import (
    Session,
    SessionCreate,
    SessionPatch,
    Workspace,
    WorkspaceCreate,
    WorkspacePatch,
)
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.integrations.process_flags import creation_flags
from zeekagent.persistence import conversation_tables as tables
from zeekagent.persistence.pagination import Paginator
from zeekagent.persistence.resource_scope import require_session, require_workspace
from zeekagent.persistence.transactions import Database, MutationResult, Transaction


def workspace_record(row: RowMapping) -> Workspace:
    return Workspace(
        id=row["id"],
        version=row["version"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        root_path=row["canonical_root"],
        name=row["display_name"],
        vcs_kind=row["vcs_kind"],
        configuration_version=row["configuration_version"],
        archived=row["archived_at"] is not None,
        deleted_at=row["deleted_at"],
    )


def session_record(row: RowMapping) -> Session:
    return Session(
        id=row["id"],
        version=row["version"],
        created_at=row["created_at"],
        updated_at=row["updated_at"],
        workspace_id=row["workspace_id"],
        title=row["title"],
        mode=row["default_agent"],
        model_ref=row["model_ref"],
        reasoning_effort=row["reasoning_effort"],
        permission_level=row["permission_level"],
        execution_mode=row["execution_mode"],
        parent_session_id=row["parent_session_id"],
        working_copy_id=row["working_copy_id"],
        active_run_id=row["active_run_id"],
        archived=row["archived_at"] is not None,
        context_epoch=row["context_epoch"],
        deleted_at=row["deleted_at"],
        purged_at=row["purged_at"],
        deletion_job_id=row["deletion_job_id"],
    )


def inspect_workspace(root: str) -> tuple[Path, Literal["git", "none"], dict[str, JsonValue]]:
    try:
        path = Path(root).expanduser().resolve(strict=True)
        if not path.is_dir():
            raise ValueError("The workspace root is not a directory.")
        stat = path.stat()
    except (OSError, ValueError, RuntimeError) as exc:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "The workspace directory is not accessible.", 422
        ) from exc
    vcs: Literal["git", "none"] = "none"
    git = shutil.which("git")
    if git is not None:
        try:
            result = subprocess.run(
                [git, "-C", str(path), "rev-parse", "--is-inside-work-tree"],
                capture_output=True,
                timeout=5,
                check=False,
                creationflags=creation_flags(),
            )
            if result.returncode == 0 and result.stdout.strip() == b"true":
                vcs = "git"
        except (OSError, subprocess.TimeoutExpired):
            pass
    return path, vcs, {"device": stat.st_dev, "inode": stat.st_ino}


async def configuration_event(
    transaction: Transaction, kind: str, resource: Workspace | Session
) -> None:
    await transaction.append_event(
        EventDraft(
            type="configuration.changed",
            session_id=resource.id if kind == "session" else None,
            payload={
                "resource_kind": kind,
                "resource_id": resource.id,
                "version": resource.version,
                "config_digest": content_digest(resource.model_dump(mode="json")),
            },
        )
    )


class ResourceService:
    def __init__(
        self,
        database: Database,
        prepare_copy: Callable[[Transaction, Session], Awaitable[str | None]] | None = None,
        verify_agent: Callable[[str, str | None], Awaitable[None]] | None = None,
        default_mode: Callable[[str | None], Awaitable[str | None]] | None = None,
    ) -> None:
        self.database = database
        self.prepare_copy = prepare_copy
        self.verify_agent = verify_agent
        self.default_mode = default_mode
        self.paginator = Paginator(database)

    async def get_workspace(self, resource_id: str) -> Workspace:
        async with self.database.engine.connect() as connection:
            return workspace_record(await require_workspace(connection, resource_id))

    async def create_workspace(self, request: WorkspaceCreate, key: str | None) -> MutationResult:
        prepared: tuple[Path, Literal["git", "none"], dict[str, JsonValue]] | None = None

        async def prepare() -> None:
            nonlocal prepared
            prepared = await asyncio.to_thread(inspect_workspace, request.root_path)

        async def create(transaction: Transaction) -> MutationResult:
            assert prepared is not None
            path, vcs, identity = prepared
            now = utc_now()
            resource = Workspace(
                id=new_id("workspace"),
                created_at=now,
                updated_at=now,
                root_path=str(path),
                name=request.name or path.name or str(path),
                vcs_kind=vcs,
            )
            try:
                await transaction.connection.execute(
                    insert(tables.workspaces).values(
                        id=resource.id,
                        version=1,
                        created_at=now.isoformat(),
                        updated_at=now.isoformat(),
                        canonical_root=str(path),
                        display_name=resource.name,
                        vcs_kind=vcs,
                        root_identity=identity,
                        configuration_version=1,
                    )
                )
            except IntegrityError as exc:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "This workspace is already registered.", 409
                ) from exc
            await configuration_event(transaction, "workspace", resource)
            return MutationResult(
                status_code=201,
                body=resource.model_dump(mode="json"),
                headers={"Location": f"/api/v1/workspaces/{resource.id}", "ETag": '"1"'},
            )

        return await self.database.mutate(
            "POST",
            "/api/v1/workspaces",
            key,
            request.model_dump(mode="json"),
            create,
            prepare=prepare,
        )

    async def rename_workspace(self, resource_id: str, name: str, version: int) -> Workspace:
        return await self.update_workspace(resource_id, WorkspacePatch(name=name), version)

    async def update_workspace(
        self, resource_id: str, request: WorkspacePatch, version: int
    ) -> Workspace:
        values = request.model_dump(exclude_unset=True)
        if "name" in values:
            values["display_name"] = values.pop("name")
        if "archived" in values:
            values["archived_at"] = utc_now().isoformat() if values.pop("archived") else None
        values["updated_at"] = utc_now().isoformat()
        async with self.database.transaction() as transaction:
            await require_workspace(transaction.connection, resource_id)
            await transaction.update_versioned(tables.workspaces, resource_id, version, values)
            row = (
                (
                    await transaction.connection.execute(
                        select(tables.workspaces).where(tables.workspaces.c.id == resource_id)
                    )
                )
                .mappings()
                .one()
            )
            resource = workspace_record(row)
            await configuration_event(transaction, "workspace", resource)
        return resource

    async def list_workspaces(
        self,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
        archived: bool | None = None,
        deleted: bool = False,
    ) -> SnapshotPage:
        async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
            statement = select(tables.workspaces).where(
                tables.workspaces.c.deleted_at.is_not(None)
                if deleted
                else tables.workspaces.c.deleted_at.is_(None)
            )
            if archived is not None:
                statement = statement.where(
                    tables.workspaces.c.archived_at.is_not(None)
                    if archived
                    else tables.workspaces.c.archived_at.is_(None)
                )
            rows = (
                await transaction.connection.execute(
                    statement.order_by(tables.workspaces.c.created_at, tables.workspaces.c.id)
                )
            ).mappings()
            return [workspace_record(row).model_dump(mode="json") for row in rows]

        return await self.paginator.page(
            {"resource": "workspaces", "archived": archived, "deleted": deleted},
            reader,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )

    async def get_session(self, resource_id: str) -> Session:
        async with self.database.engine.connect() as connection:
            return session_record(await require_session(connection, resource_id))

    async def prepare_session(self, request: SessionCreate) -> Session:
        """Prepare an internal session seed without making it externally visible."""
        effective_mode = request.mode
        if not effective_mode and self.default_mode is not None:
            effective_mode = await self.default_mode(request.workspace_id)
        if request.workspace_id is not None:
            async with self.database.engine.connect() as connection:
                workspace = workspace_record(
                    await require_workspace(connection, request.workspace_id, writable=True)
                )
            if not request.mode and self.default_mode is None:
                from zeekagent.configuration.files import load_document

                document = await load_document(Path(workspace.root_path), workspace=True)
                configured = document.settings.get("default_agent")
                if configured is not None and (
                    not isinstance(configured, str) or not configured.strip()
                ):
                    raise ServiceError(
                        ErrorCode.INVALID_REQUEST, "The workspace default Agent is invalid.", 422
                    )
                effective_mode = configured
        effective_mode = effective_mode or "deepbuild"
        if self.verify_agent is not None:
            await self.verify_agent(effective_mode, request.workspace_id)
        elif effective_mode not in {"plan", "ultrabuild", "deepbuild"}:
            raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "The main agent is unavailable.", 404)
        now = utc_now()
        return Session(
            id=new_id("session"),
            created_at=now,
            updated_at=now,
            **{**request.model_dump(), "mode": effective_mode},
        )

    async def insert_session(self, transaction: Transaction, resource: Session) -> Session:
        """Persist a prepared seed inside an import, fork, or first-message transaction."""
        if resource.workspace_id is not None:
            await require_workspace(transaction.connection, resource.workspace_id, writable=True)
        await transaction.connection.execute(
            insert(tables.sessions).values(
                id=resource.id,
                version=1,
                created_at=resource.created_at.isoformat(),
                updated_at=resource.updated_at.isoformat(),
                workspace_id=resource.workspace_id,
                title=resource.title,
                default_agent=resource.mode,
                model_ref=resource.model_ref,
                reasoning_effort=resource.reasoning_effort,
                permission_level=resource.permission_level,
                execution_mode=resource.execution_mode,
                context_epoch=0,
            )
        )
        if self.prepare_copy is not None:
            resource.working_copy_id = await self.prepare_copy(transaction, resource)
        await configuration_event(transaction, "session", resource)
        return resource

    async def create_session(self, request: SessionCreate, key: str | None) -> MutationResult:
        """Internal seed entry point; public creation requires a first message."""
        resource: Session | None = None

        async def prepare() -> None:
            nonlocal resource
            resource = await self.prepare_session(request)

        async def create(transaction: Transaction) -> MutationResult:
            assert resource is not None
            saved = await self.insert_session(transaction, resource)
            return MutationResult(
                status_code=201,
                body=saved.model_dump(mode="json"),
                headers={"Location": f"/api/v1/sessions/{saved.id}", "ETag": '"1"'},
            )

        return await self.database.mutate(
            "POST",
            "/internal/session-seeds",
            key,
            request.model_dump(mode="json", exclude_unset=True),
            create,
            prepare=prepare,
        )

    async def update_session(
        self, resource_id: str, request: SessionPatch, version: int, *, key: str | None = None
    ) -> Session:
        path = f"/internal/command-sessions/{resource_id}"
        semantics = request.model_dump(mode="json", exclude_unset=True)
        headers = {"If-Match": f'"{version}"'}
        if key is not None:
            cached = await self.database.replay(
                "PATCH", path, key, semantics, semantic_headers=headers
            )
            if cached is not None:
                return Session.model_validate(cached.body)
        values = request.model_dump(exclude_unset=True)
        if "mode" in values:
            if self.verify_agent is not None:
                current = await self.get_session(resource_id)
                if current.version != version:
                    raise ServiceError(
                        ErrorCode.VERSION_CONFLICT, "The session version changed.", 412
                    )
                await self.verify_agent(values["mode"], current.workspace_id)
            elif values["mode"] not in {"plan", "ultrabuild", "deepbuild"}:
                raise ServiceError(
                    ErrorCode.RESOURCE_NOT_FOUND, "The main agent is not available.", 404
                )
            values["default_agent"] = values.pop("mode")
        if "archived" in values:
            values["archived_at"] = utc_now().isoformat() if values.pop("archived") else None
        values["updated_at"] = utc_now().isoformat()

        async def change(transaction: Transaction) -> MutationResult:
            await require_session(transaction.connection, resource_id)
            if "title" in values:
                from zeekagent.persistence.session_titles import protect_manual_title

                await protect_manual_title(transaction, resource_id)
            await transaction.update_versioned(tables.sessions, resource_id, version, values)
            row = (
                (
                    await transaction.connection.execute(
                        select(tables.sessions).where(tables.sessions.c.id == resource_id)
                    )
                )
                .mappings()
                .one()
            )
            resource = session_record(row)
            if (
                not resource.archived
                and resource.working_copy_id is None
                and self.prepare_copy is not None
            ):
                resource.working_copy_id = await self.prepare_copy(transaction, resource)
            await configuration_event(transaction, "session", resource)
            return MutationResult(status_code=200, body=resource.model_dump(mode="json"))

        if key is not None:
            result = await self.database.mutate(
                "PATCH", path, key, semantics, change, semantic_headers=headers
            )
        else:
            async with self.database.transaction() as transaction:
                result = await change(transaction)
        return Session.model_validate(result.body)

    async def list_sessions(
        self,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
        workspace_id: str | None,
        archived: bool | None,
        parent_session_id: str | None,
        deleted: bool = False,
    ) -> SnapshotPage:
        query: dict[str, JsonValue] = {
            "resource": "sessions",
            "deleted": deleted,
            "workspace_id": workspace_id,
            "archived": archived,
            "parent_session_id": parent_session_id,
        }

        async def reader(transaction: Transaction) -> list[dict[str, JsonValue]]:
            statement = select(tables.sessions).where(
                tables.sessions.c.deleted_at.is_not(None)
                if deleted
                else tables.sessions.c.deleted_at.is_(None)
            )
            if workspace_id is not None:
                statement = statement.where(tables.sessions.c.workspace_id == workspace_id)
            if parent_session_id is not None:
                statement = statement.where(
                    tables.sessions.c.parent_session_id == parent_session_id
                )
            if archived is not None:
                statement = statement.where(
                    tables.sessions.c.archived_at.is_not(None)
                    if archived
                    else tables.sessions.c.archived_at.is_(None)
                )
            rows = (
                await transaction.connection.execute(
                    statement.order_by(tables.sessions.c.created_at, tables.sessions.c.id)
                )
            ).mappings()
            return [session_record(row).model_dump(mode="json") for row in rows]

        return await self.paginator.page(
            query, reader, limit=limit, cursor=cursor, snapshot_cursor=snapshot_cursor
        )
