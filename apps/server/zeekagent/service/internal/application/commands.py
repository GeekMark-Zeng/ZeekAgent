"""Dispatch built-ins through the same versioned application services as typed routes."""

import asyncio
from typing import cast

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.engines.runtime.context.api.context_clear import ContextClearService
from zeekagent.adapters.engines.runtime.execution.api.resources import ResourceService
from zeekagent.adapters.storage.api.approval_tables import grants
from zeekagent.adapters.storage.api.conversation_tables import session_messages
from zeekagent.adapters.storage.api.history_queries import message_view
from zeekagent.adapters.storage.api.transactions import Database, MutationResult, Transaction
from zeekagent.config import AppSettings
from zeekagent.domain.commands import (
    CatalogKind,
    CommandExecute,
    CommandResult,
    ExportArguments,
    GoalArguments,
)
from zeekagent.domain.contexts import ContextClear
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.forks import ForkPreviewCreate
from zeekagent.domain.resources import SessionPatch
from zeekagent.domain.serialization import new_id
from zeekagent.security.tool_permissions import tool_permissions
from zeekagent.service.internal.application.catalogs import CatalogService
from zeekagent.service.internal.application.exports import ExportService
from zeekagent.service.internal.application.fork_previews import ForkPreviewService
from zeekagent.service.internal.application.session_trees import read_tree

COMMAND_PATH = "/api/v1/commands/execute"


class CommandService:
    def __init__(
        self,
        database: Database,
        settings: AppSettings,
        resources: ResourceService,
        forks: ForkPreviewService,
        exports: ExportService,
    ) -> None:
        self.database, self.settings, self.resources = database, settings, resources
        self.forks, self.exports = forks, exports
        self.catalogs = CatalogService(database, settings)
        self.lock = asyncio.Lock()

    async def execute(self, request: CommandExecute, key: str) -> MutationResult:
        semantics = request.model_dump(mode="json", exclude_unset=True)
        async with self.lock:
            replay = await self.database.replay("POST", COMMAND_PATH, key, semantics)
            if replay is not None:
                return replay
            if request.session_id is not None:
                await self.resources.get_session(request.session_id)

            async def reserve(transaction: Transaction) -> MutationResult:
                body: dict[str, JsonValue] = {"dispatch_id": new_id("command")}
                if request.name == "fork":
                    assert request.session_id is not None
                    query = message_view(request.session_id)
                    message_id = request.args.get("message_id")
                    if message_id is not None:
                        query = query.where(session_messages.c.message_id == message_id)
                    value = await transaction.connection.scalar(
                        query.order_by(None).order_by(session_messages.c.ordinal.desc()).limit(1)
                    )
                    if value is None:
                        raise ServiceError(
                            ErrorCode.RESOURCE_NOT_FOUND,
                            "No saved message was selected for the fork.",
                            404,
                        )
                    body["fork"] = {
                        "message_id": value["id"],
                        "expected_message_version": value["version"],
                    }
                return MutationResult(status_code=200, body=body)

            reservation = await self.database.mutate(
                "POST", "/internal/command-reservations", key, semantics, reserve
            )
            result = await self._dispatch(request, reservation.body)

            async def finish(transaction: Transaction) -> MutationResult:
                return MutationResult(status_code=200, body=result.model_dump(mode="json"))

            return await self.database.mutate("POST", COMMAND_PATH, key, semantics, finish)

    async def _dispatch(
        self, request: CommandExecute, reservation: dict[str, JsonValue]
    ) -> CommandResult:
        name, session_id = request.name, request.session_id
        dispatch_id = str(reservation["dispatch_id"])
        session_url = f"/api/v1/sessions/{session_id}"
        if name == "goal":
            from zeekagent.adapters.engines.langgraph.agent.api.verification_policy import (
                VerificationPolicyService,
            )
            from zeekagent.adapters.storage.api.verification_policy import (
                VerificationPolicyRepository,
            )

            assert session_id is not None
            return await VerificationPolicyService(
                VerificationPolicyRepository(self.database)
            ).execute(session_id, GoalArguments.model_validate(request.args), dispatch_id)
        if name == "model":
            assert session_id is not None and request.expected_version is not None
            patch = SessionPatch(model_ref=str(request.args["model_ref"]))
            updated_session = await self.resources.update_session(
                session_id, patch, request.expected_version, key=dispatch_id
            )
            return CommandResult(
                data={
                    "session": updated_session.model_dump(mode="json"),
                    "effective_at": "next_turn",
                },
                resource_url=session_url,
            )
        if name == "clear":
            assert session_id is not None and request.expected_version is not None
            result = await ContextClearService(self.database).clear(
                session_id,
                ContextClear(expected_context_version=request.expected_version),
                request.expected_version,
                dispatch_id,
            )
            return CommandResult(data=result.body, resource_url=session_url + "/context")
        if name == "fork":
            assert session_id is not None
            result = await self.forks.create(
                session_id, ForkPreviewCreate.model_validate(reservation["fork"]), dispatch_id
            )
            return CommandResult(
                kind="preview", data=result.body, resource_url=session_url + "/forks"
            )
        if name == "export":
            assert session_id is not None
            result = await self.exports.accept(
                session_id, ExportArguments.model_validate(request.args), dispatch_id
            )
            return CommandResult(
                kind="job", data=result.body, resource_url=f"/api/v1/jobs/{result.body['job_id']}"
            )
        if name == "tree":
            assert session_id is not None
            tree = await read_tree(self.database, session_id, self.settings.forks.max_tree_sessions)
            return CommandResult(
                data=tree.model_dump(mode="json"), resource_url=session_url + "/tree"
            )
        if name == "help":
            commands = await self.catalogs.commands(session_id)
            selected = request.args.get("command")
            if selected is not None:
                commands = [item for item in commands if item.name == selected]
                if not commands:
                    raise ServiceError(
                        ErrorCode.RESOURCE_NOT_FOUND, "Built-in command not found.", 404
                    )
            return CommandResult(
                data={"commands": [item.model_dump(mode="json") for item in commands]},
                resource_url="/api/v1/commands",
            )
        if name in {"agents", "skills", "mcp"}:
            page = await self.catalogs.page(
                cast(CatalogKind, name),
                session_id,
                None,
                limit=200,
                cursor=None,
                snapshot_cursor=None,
            )
            return CommandResult(
                data=page.model_dump(mode="json"), resource_url=f"/api/v1/catalogs/{name}"
            )
        return await self._permissions(session_id)

    async def _permissions(self, session_id: str | None) -> CommandResult:
        session = await self.resources.get_session(session_id) if session_id else None
        workspace_id = session.workspace_id if session else None
        async with self.database.engine.connect() as connection:
            values = await connection.scalars(select(grants.c.snapshot_json))
            selected = [
                value
                for value in values
                if value["scope"] == "user"
                or (value["scope"] == "session" and value["scope_id"] == session_id)
                or (value["scope"] == "workspace" and value["scope_id"] == workspace_id)
            ]
        return CommandResult(
            data={
                "configured_ceilings": tool_permissions(
                    session.permission_level if session else "workspace_full"
                ).model_dump(mode="json"),
                "session_permission_level": session.permission_level if session else None,
                "authority": "session" if session else "default",
                "grants": selected,
                "execution_mode": session.execution_mode if session else None,
            },
            resource_url="/api/v1/grants",
        )
