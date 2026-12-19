"""Bind web reads to current permission, native approvals, receipts, and complete artifacts."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urljoin

import httpcore
import httpx
from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.engines.langgraph.execution.api.agent_policy import AgentPolicy
from zeekagent.adapters.engines.langgraph.execution.api.approvals import ApprovalService
from zeekagent.adapters.engines.langgraph.execution.api.file_mutations import FileMutationCall
from zeekagent.adapters.engines.langgraph.execution.api.grants import GrantService
from zeekagent.adapters.engines.langgraph.execution.api.human_tools import review_operation
from zeekagent.adapters.engines.langgraph.execution.api.operations import OperationService
from zeekagent.adapters.engines.langgraph.execution.api.policy import SteeringBoundary
from zeekagent.adapters.engines.langgraph.execution.api.session_permissions import (
    current_permissions,
)
from zeekagent.adapters.engines.langgraph.execution.api.tool_artifacts import publish_tool_artifact
from zeekagent.adapters.engines.runtime.execution.api.credentials import CredentialService
from zeekagent.adapters.engines.runtime.execution.api.model_selection import ModelResolver
from zeekagent.adapters.engines.runtime.execution.api.runtime import overlay
from zeekagent.adapters.network.api.web_content import readable_text
from zeekagent.adapters.network.api.web_search import (
    SEARCH_ENDPOINTS,
    search_bytes,
    search_web,
)
from zeekagent.adapters.network.api.web_transport import WebClient, normalize_url
from zeekagent.adapters.storage.api.approval_tables import approvals
from zeekagent.adapters.storage.api.artifacts import ArtifactService
from zeekagent.adapters.storage.api.run_repository import run_record, run_row
from zeekagent.config import AppSettings
from zeekagent.domain.approvals import GrantScope
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import Limits, SearchSettings
from zeekagent.domain.operations import ExecutionContext, Operation
from zeekagent.domain.runs import Run, RunConfiguration
from zeekagent.domain.tool_permissions import ToolPermissionSnapshot
from zeekagent.domain.web_tools import WebFetchInput, WebSearchInput, WebSettings

Result = dict[str, JsonValue]


class WebTools:
    def __init__(
        self,
        artifacts: ArtifactService,
        credentials: CredentialService,
        settings: AppSettings,
        run: Run,
        configuration: RunConfiguration,
        invocation_id: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.artifacts, self.credentials, self.settings = artifacts, credentials, settings
        self.run, self.configuration, self.invocation_id = run, configuration, invocation_id
        self.database = artifacts.database
        self.operations = OperationService(self.database, artifacts)
        self.grants = GrantService(self.database)
        self.approvals = ApprovalService(self.database)
        self.resolver = ModelResolver(self.database, settings)
        self.frozen = ToolPermissionSnapshot.model_validate(configuration.tool_permissions)
        self.web = WebSettings.model_validate(configuration.web)
        self.search = SearchSettings.model_validate(configuration.search)
        self.transport = transport
        self.agent_policy = AgentPolicy(self.database, settings, configuration)

    async def authorize(self, name: str) -> None:
        live = await current_permissions(
            self.resolver,
            self.run.session_id,
            self.run.id,
        )
        live.agent = await self.agent_policy.current_limit(name)
        if any(
            limit.allowed_tools is not None and name not in limit.allowed_tools
            for limit in (*self.frozen.limits("frozen"), *live.limits("live"))
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The web tool is excluded by current permissions.", 403
            )
        async with self.database.engine.connect() as connection:
            current = run_record(await run_row(connection, self.run.id))
        if current.status != "running" or current.generation != self.run.generation:
            raise ServiceError(
                ErrorCode.RUN_GENERATION_CONFLICT, "The web request owner changed.", 409
            )
        if current.pending_input_ids and not self.configuration.inline_workflow_guidance:
            from zeekagent.adapters.storage.api.workflow_activity import inline_guidance_enabled

            if not await inline_guidance_enabled(self.database, current, self.configuration):
                raise SteeringBoundary()
        if name == "web_search":
            await self.search_settings()

    async def search_settings(self) -> bool:
        user, project = await self.resolver.documents(self.configuration.workspace_id)
        personal = SearchSettings.model_validate(
            overlay(self.settings.search, user.settings.get("search", {}))
        )
        effective = SearchSettings.model_validate(
            overlay(personal, project.settings.get("search", {}))
        )
        if (
            not effective.enabled
            or not self.search.enabled
            or (effective.provider, effective.credential_ref)
            != (self.search.provider, self.search.credential_ref)
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The search target changed or was disabled.", 403
            )
        if self.search.credential_ref is None:
            raise ServiceError(
                ErrorCode.CREDENTIAL_UNAVAILABLE,
                "Configure settings.search.credential_ref with a search_api_key credential "
                "for the next turn.",
                503,
            )
        return personal.enabled and (personal.provider, personal.credential_ref) == (
            self.search.provider,
            self.search.credential_ref,
        )

    async def perform(
        self,
        call: FileMutationCall,
        suffix: str,
        name: str,
        action: Result,
        *,
        configured: bool,
        high_risk: bool,
        execute: Callable[[Operation, WebClient], Awaitable[Result]],
    ) -> Result:
        await self.authorize(name)
        operation = await self.operations.register(
            call.logical_key + suffix,
            action,
            {"url": action["url"]},
            ExecutionContext(mode=self.configuration.execution_mode),
            run_id=self.run.id,
            generation=self.run.generation,
            invocation_id=self.invocation_id,
        )
        call.operation = operation
        if operation.status == "succeeded" and isinstance(operation.result, dict):
            # Replaying a multi-hop tool must preserve native interrupt ordering.
            async with self.database.engine.connect() as connection:
                previous = await connection.scalar(
                    select(approvals.c.id).where(approvals.c.operation_id == operation.id)
                )
            if previous is not None:
                approval = await self.approvals.get(previous)
                await review_operation(
                    self.approvals,
                    operation,
                    approval.high_risk,
                    tuple(scope for scope in approval.allowed_grant_scopes if scope != "none"),
                )
            return operation.result
        if operation.status == "failed":
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "This web attempt already failed; issue a new tool call to retry.",
                503,
            )
        if operation.status != "not_started":
            raise ServiceError(
                ErrorCode.OPERATION_RESULT_UNKNOWN,
                "Reconcile this web request before continuing.",
                409,
                details={"recovery_required": True},
            )
        async with self.database.transaction() as transaction:
            existing = await transaction.connection.scalar(
                select(approvals.c.id).where(approvals.c.operation_id == operation.id)
            )
            grant = (
                None if high_risk or configured else await self.grants.match(transaction, operation)
            )
        scopes: tuple[GrantScope, ...] = (
            ()
            if high_risk
            else (
                ("session", "workspace", "user")
                if self.configuration.workspace_id
                else ("session", "user")
            )
        )
        reviewed = existing is not None or not (configured or grant is not None)
        if reviewed:
            await review_operation(self.approvals, operation, high_risk, scopes)

        async def authorize() -> None:
            await self.authorize(name)
            if (
                self.configuration.inline_workflow_guidance
                or self.configuration.tracks_workflow_guidance
            ):
                from zeekagent.adapters.engines.langgraph.workflows.workflow_guidance import (
                    guard_proposal,
                )
                from zeekagent.adapters.storage.api.workflow_activity import inline_guidance_enabled

                await guard_proposal(
                    self.database,
                    self.run,
                    call.source_message_id,
                    apply_pending=await inline_guidance_enabled(
                        self.database, self.run, self.configuration
                    ),
                )
            if reviewed:
                approval = await self.approvals.request(
                    operation.id, high_risk=high_risk, grant_scopes=scopes
                )
                if approval.status != "approved":
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED, "The request approval is no longer valid.", 403
                    )
            elif configured:
                if not await self.search_settings():
                    raise ServiceError(
                        ErrorCode.PERMISSION_DENIED,
                        "The configured search authorization was removed.",
                        403,
                    )
            else:
                async with self.database.transaction() as transaction:
                    if await self.grants.match(transaction, operation) is None:
                        raise ServiceError(
                            ErrorCode.PERMISSION_DENIED, "The web request grant was revoked.", 403
                        )

        await authorize()
        start = asyncio.create_task(self.operations.record_start(operation.id, operation.version))
        try:
            lease = await asyncio.shield(start)
        except asyncio.CancelledError:
            lease = await start
            await self.operations.record_result(
                lease, "failed", {"error": "cancelled_before_request"}
            )
            raise
        try:
            async with asyncio.timeout(
                Limits.model_validate(self.configuration.limits).tool_timeout_seconds
            ):
                result = await execute(
                    operation,
                    WebClient(
                        self.web.max_response_bytes, transport=self.transport, authorize=authorize
                    ),
                )
        except BaseException as error:
            await self.operations.record_result(
                lease,
                "failed",
                {"error": "web_request_incomplete", "usage": {"source": "unavailable"}},
            )
            if isinstance(
                error,
                (
                    httpx.HTTPError,
                    httpcore.NetworkError,
                    httpcore.TimeoutException,
                    TimeoutError,
                    ValueError,
                    RecursionError,
                ),
            ):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "The web request failed or returned an invalid response.",
                    503,
                ) from None
            raise
        call.operation = await self.operations.record_result(lease, "succeeded", result)
        return result

    async def fetch(self, arguments: dict[str, Any], call: FileMutationCall) -> Result:
        request = WebFetchInput.model_validate(arguments)
        url = normalize_url(request.url)
        seen = set()
        for hop in range(self.web.max_redirects + 1):
            if url in seen:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The page redirects in a loop.", 409
                )
            seen.add(url)

            async def fetch(operation: Operation, client: WebClient, url: str = url) -> Result:
                response = await client.request("GET", url, allow_private=request.allow_private)
                if 300 <= response.status_code < 400:
                    if not response.location:
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_UNAVAILABLE, "The redirect has no target.", 503
                        )
                    return {
                        "url": url,
                        "status_code": response.status_code,
                        "location": normalize_url(urljoin(url, response.location)),
                    }
                if response.status_code != 200:
                    raise ServiceError(
                        ErrorCode.DEPENDENCY_UNAVAILABLE,
                        "The web server rejected the request.",
                        503,
                        details={"upstream_status": response.status_code},
                    )
                text = await asyncio.to_thread(
                    readable_text, response.data, response.media_type, response.encoding
                )
                artifact = await publish_tool_artifact(
                    self.artifacts,
                    operation,
                    self.run,
                    text.encode("utf-8") if text is not None else response.data,
                    "text/plain" if text is not None else response.media_type,
                    "page.txt" if text is not None else "page.bin",
                )
                return {
                    "url": url,
                    "status_code": 200,
                    "artifact_id": artifact.id,
                    "source_media_type": response.media_type,
                    "text": text[: self.web.preview_chars] if text is not None else None,
                    "truncated": text is not None and len(text) > self.web.preview_chars,
                }

            result = await self.perform(
                call,
                f":fetch:{hop}",
                "web_fetch",
                {
                    "tool": "web_fetch",
                    "url": url,
                    "allow_private": request.allow_private,
                    "max_bytes": self.web.max_response_bytes,
                },
                configured=False,
                high_risk=request.allow_private,
                execute=fetch,
            )
            if result.get("status_code") == 200:
                return result
            url = str(result["location"])
        raise ServiceError(
            ErrorCode.CAPACITY_EXCEEDED, "The page exceeded its redirect limit.", 409
        )

    async def search_query(self, arguments: dict[str, Any], call: FileMutationCall) -> Result:
        request = WebSearchInput.model_validate(arguments)
        configured = await self.search_settings()

        async def search(operation: Operation, client: WebClient) -> Result:
            assert self.search.credential_ref is not None
            key = await self.credentials.resolve(
                self.search.credential_ref,
                kind="search_api_key",
                workspace_id=self.configuration.workspace_id,
            )
            if not isinstance(key, str):
                raise ServiceError(
                    ErrorCode.INVALID_REQUEST, "Search requires an API key string.", 422
                )
            raw = await search_web(self.search.provider, key, request, client)
            values = raw.get("results")
            if not isinstance(values, list):
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE, "The search result list is invalid.", 503
                )
            artifact = await publish_tool_artifact(
                self.artifacts,
                operation,
                self.run,
                search_bytes(raw),
                "application/json",
                "search.json",
            )
            preview: list[JsonValue] = []
            remaining = self.web.preview_chars
            for item in values[: request.max_results]:
                if not isinstance(item, dict) or not isinstance(item.get("url"), str):
                    raise ValueError("The search result requires an object with a URL.")
                link = normalize_url(item["url"])
                title = str(item.get("title", ""))[:200]
                remaining -= len(link) + len(title)
                if remaining < 0:
                    break
                content = str(item.get("content", ""))[:remaining]
                remaining -= len(content)
                preview.append({"title": title, "url": link, "content": content})
            usage = raw.get("usage")
            credits = usage.get("credits") if isinstance(usage, dict) else None
            return {
                "provider": self.search.provider,
                "query": request.query,
                "results": preview,
                "result_count": len(values),
                "truncated": len(preview) < len(values) or remaining <= 0,
                "artifact_id": artifact.id,
                "usage": {
                    "provider": self.search.provider,
                    "credits": credits if type(credits) in {int, float} else None,
                    "cost_amount": None,
                    "currency": None,
                    "request_attempts": 1,
                },
            }

        return await self.perform(
            call,
            ":search",
            "web_search",
            {
                "tool": "web_search",
                "url": SEARCH_ENDPOINTS[self.search.provider],
                "provider": self.search.provider,
                "credential_ref": self.search.credential_ref,
                "arguments": request.model_dump(mode="json"),
                "max_bytes": self.web.max_response_bytes,
            },
            configured=configured,
            high_risk=not configured,
            execute=search,
        )
