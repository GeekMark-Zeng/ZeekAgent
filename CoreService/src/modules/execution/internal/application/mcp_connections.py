"""Admit session-scoped MCP connections and publish only explicitly approved tool catalogs."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

import httpx2
from sqlalchemy import insert, select

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.events import EventDraft
from zeekagent.domain.jobs import Job, McpConnectionJobResult
from zeekagent.domain.mcp import (
    McpConnection,
    McpConnectionCreate,
    McpConnectionPage,
    McpServer,
    McpTool,
    McpToolPage,
    McpToolPatch,
)
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import content_digest, new_id, utc_now
from zeekagent.modules.capabilities.mcp.api.mcp_session import McpSession
from zeekagent.modules.capabilities.mcp.api.mcp_transports import native_client
from zeekagent.modules.contracts.api.cleanup import complete_cleanup
from zeekagent.modules.execution.internal.application.credentials import CredentialService
from zeekagent.modules.execution.internal.application.job_approvals import JobApprovalService
from zeekagent.modules.execution.internal.application.mcp_servers import McpServerService
from zeekagent.modules.execution.internal.application.operations import OperationService
from zeekagent.modules.storage.api.approval_repository import supersede_approvals
from zeekagent.modules.storage.api.conversation_tables import sessions
from zeekagent.modules.storage.api.job_tables import jobs as job_records
from zeekagent.modules.storage.api.jobs import JobLease, JobService, job_event, job_row
from zeekagent.modules.storage.api.mcp_repository import (
    connection_event,
    connection_row,
    publish_catalog,
    save_connection,
)
from zeekagent.modules.storage.api.mcp_tables import mcp_connections, mcp_tools
from zeekagent.modules.storage.api.pagination import Paginator
from zeekagent.modules.storage.api.resource_records import session_record
from zeekagent.modules.storage.api.resource_tables import resource_catalog
from zeekagent.modules.storage.api.transactions import MutationResult, Transaction


class McpConnectionService:
    def __init__(
        self,
        servers: McpServerService,
        jobs: JobService,
        credentials: CredentialService,
        reviews: JobApprovalService,
        operations: OperationService,
        transport: httpx2.AsyncBaseTransport | None = None,
    ):
        self.servers, self.jobs, self.credentials = servers, jobs, credentials
        self.reviews, self.operations, self.transport = reviews, operations, transport
        self.database, self.settings = jobs.database, servers.settings
        self.paginator = Paginator(self.database)
        self.live: dict[str, McpSession] = {}
        self.oauth_factory: (
            Callable[[McpServer, Callable[[], Awaitable[None]]], Awaitable[httpx2.Auth]] | None
        ) = None

    async def get(self, identifier: str) -> McpConnection:
        async with self.database.engine.connect() as connection:
            return McpConnection.model_validate(
                (await connection_row(connection, identifier))["snapshot_json"]
            )

    async def create(
        self,
        server_id: str,
        request: McpConnectionCreate,
        key: str,
        *,
        expected_server: McpServer | None = None,
    ) -> MutationResult:
        path = f"/api/v1/mcp-servers/{server_id}/connections"
        body = request.model_dump(mode="json")
        replay = await self.database.replay("POST", path, key, body)
        if replay is not None:
            return replay
        server = await self.servers.get(server_id)
        if expected_server is not None and (
            server.id != expected_server.id or server.connection != expected_server.connection
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The frozen MCP server target changed.", 403
            )
        digest = content_digest(server.connection.model_dump(mode="json"))
        container_binding = None
        if (
            server.connection.transport == "stdio"
            and server.connection.execution_mode == "isolated"
        ):
            from zeekagent.modules.execution.internal.application.mcp_container import (
                prepare_container,
            )

            container_binding = await prepare_container(
                self.database, self.settings, request.session_id, server.connection
            )

        async def accept(transaction: Transaction) -> MutationResult:
            current_version = await transaction.connection.scalar(
                select(resource_catalog.c.version).where(
                    resource_catalog.c.id == server_id, resource_catalog.c.deleted.is_(False)
                )
            )
            if current_version != server.version or not server.enabled:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Enable and reread the current MCP server before connecting.",
                    409,
                )
            value = (
                (
                    await transaction.connection.execute(
                        select(sessions).where(sessions.c.id == request.session_id)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if value is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Session not found.", 404)
            session = session_record(value)
            context = request.execution_context
            if (
                server.source.scope_id not in {None, session.workspace_id}
                or context.mode != session.execution_mode
                or context.environment_id is not None
                or context.working_copy_id not in {None, session.working_copy_id}
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "The MCP execution context does not match this session.",
                    403,
                )
            if server.connection.transport == "stdio":
                if server.connection.execution_mode != context.mode and not (
                    context.mode == "isolated"
                    and server.connection.execution_mode == "trusted_local"
                    and context.trusted_host_mcp
                    and server.connection.trusted_host
                ):
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "The MCP process mode does not match the approved execution context.",
                        403,
                    )
            if container_binding is not None:
                if container_binding.working_copy_id != session.working_copy_id:
                    raise ServiceError(
                        ErrorCode.VERSION_CONFLICT,
                        "The MCP working copy changed during admission.",
                        412,
                    )
                context = context.model_copy(update={"working_copy_id": session.working_copy_id})
            row = (
                (
                    await transaction.connection.execute(
                        select(mcp_connections).where(
                            mcp_connections.c.server_id == server_id,
                            mcp_connections.c.session_id == session.id,
                        )
                    )
                )
                .mappings()
                .one_or_none()
            )
            existing = McpConnection.model_validate(row["snapshot_json"]) if row else None
            if row is not None and existing and existing.job_id:
                stored_job = await job_row(transaction, existing.job_id)
                job = Job.model_validate(stored_job["snapshot_json"])
                if job.status == "recovery_required":
                    raise ServiceError(
                        ErrorCode.OPERATION_RESULT_UNKNOWN,
                        "Reconcile the previous MCP startup before connecting again.",
                        409,
                    )
                if job.status in {
                    "queued",
                    "running",
                    "cancelling",
                    "waiting_approval",
                } or existing.status in {
                    "ready",
                    "idle",
                    "connecting",
                    "closing",
                }:
                    if container_binding is not None:
                        from zeekagent.modules.execution.internal.application.mcp_container import (
                            McpContainerBinding,
                        )

                        old_binding = stored_job["payload_json"].get("container")
                        if old_binding is None or McpContainerBinding.model_validate(
                            old_binding
                        ).model_dump(exclude={"environment_id"}) != container_binding.model_dump(
                            exclude={"environment_id"}
                        ):
                            raise ServiceError(
                                ErrorCode.DEPENDENCY_CONFLICT,
                                "Close the existing MCP connection "
                                "before changing its container scope.",
                                409,
                            )
                    existing_context = (
                        existing.execution_context.model_copy(update={"environment_id": None})
                        if container_binding
                        else existing.execution_context
                    )
                    if existing_context != context or row["server_digest"] != digest:
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT,
                            "Close the existing MCP connection before changing its context.",
                            409,
                        )
                    return MutationResult(
                        status_code=201,
                        body=existing.model_dump(mode="json"),
                        headers={
                            "Location": path + "?session_id=" + session.id,
                            "ETag": f'"{existing.version}"',
                        },
                    )
            now = utc_now()
            identifier = existing.id if existing else new_id("mcp_connection")
            if container_binding is not None:
                context = context.model_copy(
                    update={"environment_id": container_binding.environment_id}
                )
            accepted = await self.jobs.enqueue_in_transaction(
                transaction,
                "mcp_connection",
                {
                    "connection_id": identifier,
                    "server": server.model_dump(mode="json"),
                    "execution_context": context.model_dump(mode="json"),
                    "session_id": session.id,
                    "workspace_id": session.workspace_id,
                    **(
                        {"container": container_binding.model_dump(mode="json")}
                        if container_binding is not None
                        else {}
                    ),
                },
                recovery_policy="restart",
            )
            if existing:
                resource = await save_connection(
                    transaction,
                    existing,
                    status="disconnected",
                    last_error=None,
                    job_id=accepted.body["job_id"],
                    execution_context=context,
                )
                await transaction.connection.execute(
                    mcp_connections.update()
                    .where(mcp_connections.c.id == identifier)
                    .values(server_digest=digest)
                )
            else:
                resource = McpConnection(
                    id=identifier,
                    created_at=now,
                    updated_at=now,
                    server_id=server_id,
                    session_id=session.id,
                    execution_context=context,
                    job_id=str(accepted.body["job_id"]),
                )
                await transaction.connection.execute(
                    insert(mcp_connections).values(
                        id=identifier,
                        version=1,
                        created_at=now.isoformat(),
                        updated_at=now.isoformat(),
                        server_id=server_id,
                        session_id=session.id,
                        job_id=resource.job_id,
                        status=resource.status,
                        server_digest=digest,
                        snapshot_json=resource.model_dump(mode="json"),
                    )
                )
                await connection_event(transaction, resource)
            return MutationResult(
                status_code=201,
                body=resource.model_dump(mode="json"),
                headers={
                    "Location": path + "?session_id=" + session.id,
                    "ETag": f'"{resource.version}"',
                },
            )

        return await self.database.mutate("POST", path, key, body, accept)

    async def authorize(self, identifier: str, server: McpServer) -> None:
        current = await self.servers.get(server.id)
        connection = await self.get(identifier)
        if (
            not current.enabled
            or current.connection != server.connection
            or connection.status not in {"connecting", "ready", "idle"}
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The MCP connection or its source authorization is no longer current.",
                403,
            )

    async def execute(self, lease: JobLease) -> McpConnectionJobResult:
        identifier = str(lease.payload["connection_id"])
        server = McpServer.model_validate(lease.payload["server"])
        connection = await self.get(identifier)
        from zeekagent.modules.execution.internal.application.mcp_container import (
            McpContainerBinding,
            authorize_container,
        )

        container_binding = (
            McpContainerBinding.model_validate(lease.payload["container"])
            if lease.payload.get("container")
            else None
        )
        if connection.job_id != lease.job.id:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The MCP connection belongs to another job.", 409
            )
        operation = await self.operations.register(
            "connect",
            {"kind": "mcp_connection", "server": server.model_dump(mode="json")},
            {
                "connection_id": identifier,
                "server_id": server.id,
                **(
                    {"container": container_binding.model_dump(mode="json")}
                    if container_binding is not None
                    else {}
                ),
            },
            connection.execution_context,
            job_id=lease.job.id,
        )
        if operation.status == "succeeded":
            ready = identifier in self.live and connection.status == "ready"
            if not ready and connection.status not in {"disconnected", "closing"}:
                async with self.database.transaction() as transaction:
                    current = McpConnection.model_validate(
                        (await connection_row(transaction.connection, identifier))["snapshot_json"]
                    )
                    if current.job_id == lease.job.id and current.status not in {
                        "disconnected",
                        "closing",
                    }:
                        await save_connection(
                            transaction, current, status="disconnected", last_error=None
                        )
            return McpConnectionJobResult(
                connection_id=identifier,
                status="ready" if ready else "disconnected",
            )
        if operation.status in {"running", "unknown"}:
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile the existing MCP startup operation before resuming.",
                409,
            )
        if operation.status == "failed":
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The previous MCP startup operation was aborted.", 403
            )
        await self.reviews.review(lease, operation.id, high_risk=True)
        expected_connection_version = connection.version
        async with self.database.transaction() as transaction:
            connection = McpConnection.model_validate(
                (await connection_row(transaction.connection, identifier))["snapshot_json"]
            )
            if (
                connection.version != expected_connection_version
                or connection.job_id != lease.job.id
                or connection.status not in {"disconnected", "failed"}
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "The MCP connection changed before startup was dispatched.",
                    409,
                )
            await save_connection(transaction, connection, status="connecting", last_error=None)
        effect = None
        actor: McpSession | None = None
        try:

            async def authorize() -> None:
                await self.authorize(identifier, server)
                if container_binding is not None and server.connection.transport == "stdio":
                    await authorize_container(
                        self.database, self.settings, server.connection, container_binding
                    )

            async def catalog_changed(catalog: list[dict[str, Any]]) -> None:
                await authorize()
                async with self.database.transaction() as transaction:
                    current = McpConnection.model_validate(
                        (await connection_row(transaction.connection, identifier))["snapshot_json"]
                    )
                    if current.job_id != lease.job.id or current.status not in {
                        "ready",
                        "connecting",
                    }:
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_CONFLICT,
                            "The MCP connection changed before catalog refresh.",
                            409,
                        )
                    await publish_catalog(transaction, server.id, catalog)
                    await save_connection(
                        transaction, current, status=current.status, last_error=None
                    )

            async def disconnected() -> None:
                async with self.database.transaction() as transaction:
                    current = McpConnection.model_validate(
                        (await connection_row(transaction.connection, identifier))["snapshot_json"]
                    )
                    if current.job_id == lease.job.id and current.status == "ready":
                        await save_connection(
                            transaction,
                            current,
                            status="failed",
                            last_error=Diagnostic(
                                code="mcp_catalog_connection_lost",
                                severity="warning",
                                message="The MCP connection or catalog subscription ended; "
                                "reconnect before dispatch.",
                            ),
                        )

            client = await native_client(
                server.connection,
                self.credentials,
                str(lease.payload["workspace_id"])
                if lease.payload.get("workspace_id") is not None
                else None,
                authorize,
                transport=self.transport,
                timeout_seconds=self.settings.limits.tool_timeout_seconds,
                max_response_bytes=self.settings.max_request_bytes,
                on_tools_changed=lambda: actor.notify_catalog_changed() if actor else None,
                container_spec=container_binding.spec(self.settings.data_dir, operation.id)
                if container_binding is not None
                else None,
                oauth=await self.oauth_factory(server, authorize)
                if self.oauth_factory is not None
                and server.connection.transport != "stdio"
                and server.connection.auth.type == "oauth2"
                else None,
            )
            effect = await self.operations.record_start(operation.id, operation.version)
            actor = McpSession(client, catalog_changed=catalog_changed, disconnected=disconnected)
            self.live[identifier] = actor
            await actor.start()
            await authorize()
            async with self.database.transaction() as transaction:
                current = McpConnection.model_validate(
                    (await connection_row(transaction.connection, identifier))["snapshot_json"]
                )
                if current.status != "connecting" or current.job_id != lease.job.id:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_CONFLICT,
                        "The MCP connection changed during discovery.",
                        409,
                    )
                await publish_catalog(transaction, server.id, actor.catalog())
                await save_connection(
                    transaction,
                    current,
                    status="ready",
                    last_error=None,
                    protocol_version=actor.protocol_version,
                )
            await self.operations.record_result(
                effect, "succeeded", {"connection_id": identifier, "status": "ready"}
            )
            return McpConnectionJobResult(connection_id=identifier, status="ready")
        except BaseException as error:

            async def cleanup() -> None:
                if actor is not None:
                    try:
                        await actor.close()
                    except Exception:
                        pass
                    else:
                        self.live.pop(identifier, None)
                if (
                    effect is not None
                    and (await self.operations.get(operation.id)).status == "running"
                ):
                    await self.operations.record_result(effect, "unknown", None)
                async with self.database.transaction() as transaction:
                    current = McpConnection.model_validate(
                        (await connection_row(transaction.connection, identifier))["snapshot_json"]
                    )
                    if current.status != "closing":
                        await save_connection(
                            transaction,
                            current,
                            status="failed",
                            last_error=Diagnostic(
                                code="mcp_connection_failed",
                                severity="error",
                                message="MCP startup failed; inspect the job and its operation "
                                "before retrying.",
                            ),
                        )

            await complete_cleanup(cleanup())
            if effect is None or isinstance(error, asyncio.CancelledError):
                raise
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "MCP startup did not produce a verified result.",
                409,
            ) from None

    async def list(
        self,
        server_id: str,
        session_id: str | None,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
    ) -> McpConnectionPage:
        await self.servers.get(server_id)

        async def read(transaction: Transaction) -> list[dict[str, Any]]:
            query = select(mcp_connections.c.snapshot_json).where(
                mcp_connections.c.server_id == server_id
            )
            if session_id is not None:
                query = query.where(mcp_connections.c.session_id == session_id)
            return list(
                await transaction.connection.scalars(
                    query.order_by(mcp_connections.c.created_at, mcp_connections.c.id)
                )
            )

        return McpConnectionPage.model_validate(
            (
                await self.paginator.page(
                    {"kind": "mcp_connections", "server_id": server_id, "session_id": session_id},
                    read,
                    limit=limit,
                    cursor=cursor,
                    snapshot_cursor=snapshot_cursor,
                )
            ).model_dump()
        )

    async def close(self, server_id: str, session_id: str, version: int) -> None:
        async with self.database.transaction() as transaction:
            value = await transaction.connection.scalar(
                select(mcp_connections.c.snapshot_json).where(
                    mcp_connections.c.server_id == server_id,
                    mcp_connections.c.session_id == session_id,
                )
            )
            if value is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "MCP connection not found.", 404)
            connection = McpConnection.model_validate(value)
            if connection.version != version:
                raise ServiceError(
                    ErrorCode.VERSION_CONFLICT, "The MCP connection version changed.", 412
                )
            connection = await save_connection(transaction, connection, status="closing")
            if connection.job_id:
                job = Job.model_validate(
                    (await job_row(transaction, connection.job_id))["snapshot_json"]
                )
                if job.status in {"queued", "waiting_approval"}:
                    cancelled = job.model_copy(
                        update={
                            "status": "cancelled",
                            "version": job.version + 1,
                            "updated_at": utc_now(),
                        }
                    )
                    await transaction.update_versioned(
                        job_records,
                        job.id,
                        job.version,
                        {
                            "status": "cancelled",
                            "worker_token": None,
                            "updated_at": cancelled.updated_at.isoformat(),
                            "snapshot_json": cancelled.model_dump(mode="json"),
                        },
                    )
                    await supersede_approvals(transaction, job_id=job.id)
                    await job_event(transaction, cancelled)
        actor = self.live.pop(connection.id, None)
        if actor is not None:
            await actor.close()
        async with self.database.transaction() as transaction:
            current = McpConnection.model_validate(
                (await connection_row(transaction.connection, connection.id))["snapshot_json"]
            )
            if current.status == "closing":
                await save_connection(transaction, current, status="disconnected")

    async def recover(self) -> None:
        async with self.database.transaction() as transaction:
            values = list(
                await transaction.connection.scalars(
                    select(mcp_connections.c.snapshot_json).where(
                        mcp_connections.c.status.in_(["ready", "idle", "connecting", "closing"])
                    )
                )
            )
            for value in values:
                await save_connection(
                    transaction,
                    McpConnection.model_validate(value),
                    status="disconnected",
                    last_error=Diagnostic(
                        code="mcp_connection_interrupted",
                        severity="warning",
                        message="The previous process no longer owns this connection; "
                        "reconnect explicitly.",
                    ),
                )

    async def source_changed(self, server_id: str) -> None:
        try:
            server = await self.servers.get(server_id)
        except ServiceError as error:
            if error.status_code not in {404, 409}:
                raise
            server = None
        digest = content_digest(server.connection.model_dump(mode="json")) if server else None
        async with self.database.engine.connect() as connection:
            rows = (
                (
                    await connection.execute(
                        select(mcp_connections, job_records.c.status.label("job_status"))
                        .outerjoin(job_records, job_records.c.id == mcp_connections.c.job_id)
                        .where(mcp_connections.c.server_id == server_id)
                    )
                )
                .mappings()
                .all()
            )
        for row in rows:
            if row["status"] == "disconnected" and row["job_status"] in {
                "succeeded",
                "failed",
                "cancelled",
                None,
            }:
                continue
            if server is None or not server.enabled or row["server_digest"] != digest:
                await self.close(server_id, row["session_id"], row["version"])

    async def shutdown(self) -> None:
        actors, self.live = self.live, {}
        for actor in actors.values():
            await actor.close()
        await self.recover()

    async def tools(
        self,
        server_id: str,
        *,
        limit: int,
        cursor: str | None,
        snapshot_cursor: str | None,
        session_id: str | None = None,
    ) -> McpToolPage:
        await self.servers.get(server_id)

        async def read(transaction: Transaction) -> list[dict[str, Any]]:
            if session_id is not None:
                session = (
                    (
                        await transaction.connection.execute(
                            select(sessions).where(sessions.c.id == session_id)
                        )
                    )
                    .mappings()
                    .one_or_none()
                )
                if session is None:
                    raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "Session not found.", 404)
                connected = await transaction.connection.scalar(
                    select(mcp_connections.c.id).where(
                        mcp_connections.c.server_id == server_id,
                        mcp_connections.c.session_id == session_id,
                        mcp_connections.c.status.in_(["ready", "idle"]),
                    )
                )
                if connected is None:
                    return []
            return list(
                await transaction.connection.scalars(
                    select(mcp_tools.c.snapshot_json)
                    .where(mcp_tools.c.server_id == server_id, mcp_tools.c.deleted.is_(False))
                    .order_by(mcp_tools.c.name)
                )
            )

        return McpToolPage.model_validate(
            (
                await self.paginator.page(
                    {
                        "kind": "mcp_tools",
                        "server_id": server_id,
                        **({"session_id": session_id} if session_id is not None else {}),
                    },
                    read,
                    limit=limit,
                    cursor=cursor,
                    snapshot_cursor=snapshot_cursor,
                )
            ).model_dump()
        )

    async def patch_tool(self, identifier: str, request: McpToolPatch, version: int) -> McpTool:
        async with self.database.transaction() as transaction:
            value = await transaction.connection.scalar(
                select(mcp_tools.c.snapshot_json).where(
                    mcp_tools.c.id == identifier, mcp_tools.c.deleted.is_(False)
                )
            )
            if value is None:
                raise ServiceError(ErrorCode.RESOURCE_NOT_FOUND, "MCP tool not found.", 404)
            current = McpTool.model_validate(value)
            if current.version != version:
                raise ServiceError(ErrorCode.VERSION_CONFLICT, "The MCP tool version changed.", 412)
            if (
                request.enabled
                and request.catalog_digest != current.catalog_digest
                and not (request.catalog_digest is None and current.catalog_approved)
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT,
                    "Confirm the current MCP catalog digest before enabling a tool.",
                    409,
                )
            tool = current.model_copy(
                update={
                    "version": current.version + 1,
                    "updated_at": utc_now(),
                    "enabled": request.enabled,
                    "catalog_approved": current.catalog_approved or request.enabled,
                }
            )
            await transaction.update_versioned(
                mcp_tools,
                identifier,
                version,
                {
                    "updated_at": tool.updated_at.isoformat(),
                    "snapshot_json": tool.model_dump(mode="json"),
                },
            )
            await transaction.append_event(
                EventDraft(
                    type="mcp.status",
                    payload={
                        "server_id": tool.server_id,
                        "tool_id": tool.id,
                        "version": tool.version,
                        "status": "tool_updated",
                        "diagnostics": [],
                    },
                )
            )
            return tool
