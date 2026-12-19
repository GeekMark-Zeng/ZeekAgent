"""Freeze and recheck the filesystem and image scope of isolated MCP startup."""

import asyncio
from pathlib import Path, PurePosixPath

from pydantic import Field
from sqlalchemy import select

from zeekagent.adapters.engines.runtime.execution.internal.application.resources import (
    ResourceService,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.agent_catalog import (
    AgentCatalog,
    resolve_reference,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.agent_definitions import (
    resolve_definition,
)
from zeekagent.adapters.engines.runtime.execution.internal.configuration.model_selection import (
    ModelResolver,
)
from zeekagent.adapters.filesystem.api.file_reads import ReadOnlyFiles
from zeekagent.adapters.mcp.api.container_mcp import ContainerMcpSpec
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.adapters.storage.api.working_copy_tables import working_copies
from zeekagent.config import AppSettings
from zeekagent.domain.container_network import NetworkTarget
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.mcp import StdioConnectionConfig
from zeekagent.domain.models import StrictModel
from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.domain.serialization import new_id
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot
from zeekagent.domain.working_copies import WorkingCopy
from zeekagent.security.tool_permissions import tool_permissions

from ..configuration.session_permissions import (
    current_permissions,
)


class McpContainerBinding(StrictModel):
    session_id: str
    working_copy_id: str | None
    root: str
    cwd: str
    root_identity: tuple[int, int]
    environment_id: str
    settings: SandboxSettings
    read_only: bool
    network_targets: list[NetworkTarget] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )

    def spec(self, data_dir: Path, operation_id: str) -> ContainerMcpSpec:
        return ContainerMcpSpec(
            self.settings,
            Path(self.root),
            Path(self.cwd),
            data_dir,
            operation_id,
            self.environment_id,
            self.read_only,
            tuple(self.network_targets),
        )


async def live_scope(
    database: Database, settings: AppSettings, session_id: str, definition: StdioConnectionConfig
) -> tuple[SandboxSettings, str | None]:
    session = await ResourceService(database).get_session(session_id)
    if session.archived or session.execution_mode != "isolated":
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The isolated MCP session is unavailable.", 403
        )
    user, project = await ModelResolver(database, settings).documents(session.workspace_id)
    patch = user.settings.get("sandbox", {})
    if not isinstance(patch, dict):
        raise ServiceError(ErrorCode.INVALID_REQUEST, "Sandbox settings must be an object.", 422)
    sandbox = SandboxSettings.model_validate({**settings.sandbox.model_dump(mode="json"), **patch})
    if not sandbox.enabled or sandbox.image is None:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "Configure an installed Linux image for isolated MCP.",
            503,
        )
    if definition.workspace_access == "workspace_full":
        permissions = tool_permissions(session.permission_level)
        limits = permissions.limits("live")
        if session.active_run_id is not None:
            from zeekagent.adapters.storage.api.run_configuration import read_run_configuration

            from ..runtime.agent_policy import (
                AgentPolicy,
            )

            configuration = await read_run_configuration(database, session.active_run_id)
            frozen = ToolPermissionSnapshot.model_validate(configuration.tool_permissions or {})
            live = await current_permissions(
                ModelResolver(database, settings),
                session.id,
                session.active_run_id,
            )
            limits = (*live.limits("live"), *frozen.limits("frozen"))
            limit = await AgentPolicy(database, settings, configuration).current_limit()
            read_only = limit is None or limit.permission == "workspace_readonly"
        else:
            agent = resolve_reference(
                await AgentCatalog(database, settings).available(session.workspace_id),
                "zeekagent",
            )
            read_only = (
                agent is None
                or resolve_definition(agent.definition).permission == "workspace_readonly"
            )
        if read_only or any(item.permission == "workspace_readonly" for item in limits):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Read-only session permissions exclude a writable MCP mount.",
                403,
            )
    return sandbox, session.working_copy_id


def cwd_relative(value: str | None) -> str:
    value = value or "/workspace"
    if value == "/workspace":
        return "."
    if value.startswith("/workspace/"):
        value = value[len("/workspace/") :]
    path = PurePosixPath(value)
    if path.is_absolute() or "\\" in value or ":" in value or ".." in path.parts:
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "Use an isolated MCP cwd inside /workspace.", 422
        )
    return path.as_posix()


async def prepare_container(
    database: Database, settings: AppSettings, session_id: str, definition: StdioConnectionConfig
) -> McpContainerBinding:
    sandbox, copy_id = await live_scope(database, settings, session_id, definition)
    if copy_id is not None:
        async with database.engine.connect() as connection:
            raw = await connection.scalar(
                select(working_copies.c.snapshot_json).where(working_copies.c.id == copy_id)
            )
        copy = WorkingCopy.model_validate(raw)
        if copy.status != "ready" or copy.capture_job_id is not None:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "The MCP working copy is not ready.", 409
            )
        root = Path(copy.root_path)
    else:
        root = settings.data_dir / "mcp-workspaces" / session_id

        def create_root() -> None:
            ReadOnlyFiles(settings.data_dir).target(".")
            for directory in (root.parent, root):
                if directory.exists() or directory.is_symlink():
                    ReadOnlyFiles(directory).target(".")
                else:
                    directory.mkdir()

        await asyncio.to_thread(create_root)
    relative = cwd_relative(definition.cwd)

    def inspect() -> tuple[tuple[int, int], str]:
        files = ReadOnlyFiles(root)
        cwd = files.target(relative)
        if not cwd.is_dir():
            raise ServiceError(ErrorCode.INVALID_REQUEST, "The MCP cwd is not a directory.", 422)
        return files.root_identity, str(cwd)

    identity, cwd = await asyncio.to_thread(inspect)
    return McpContainerBinding(
        session_id=session_id,
        working_copy_id=copy_id,
        root=str(root),
        cwd=cwd,
        root_identity=identity,
        environment_id="zeek-mcp-" + new_id("env"),
        settings=sandbox,
        read_only=definition.workspace_access == "workspace_readonly",
        network_targets=definition.network_targets,
    )


async def authorize_container(
    database: Database,
    settings: AppSettings,
    definition: StdioConnectionConfig,
    binding: McpContainerBinding,
) -> None:
    sandbox, copy_id = await live_scope(database, settings, binding.session_id, definition)
    if (
        sandbox != binding.settings
        or copy_id != binding.working_copy_id
        or definition.network_targets != binding.network_targets
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The MCP container settings or copy changed.", 403
        )

    def inspect() -> None:
        files = ReadOnlyFiles(Path(binding.root))
        if files.root_identity != binding.root_identity:
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "The MCP mount identity changed.", 403)
        files.target(Path(binding.cwd).relative_to(binding.root).as_posix())

    await asyncio.to_thread(inspect)
