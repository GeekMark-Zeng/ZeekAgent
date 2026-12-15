"""Own native SDK clients behind scoped credentials and bounded discovery responses."""

import importlib
import json
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx2
from anyio import CancelScope

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.ibm_iam import IbmIAMToken
from zeekagent.modules.capabilities.models.internal.integrations.provider_network import (
    provider_transport,
)
from zeekagent.modules.contracts.api.credentials import CredentialReader
from zeekagent.modules.contracts.api.threads import joined_thread


class RejectSynchronousTransport(httpx2.BaseTransport):
    def handle_request(self, request: httpx2.Request) -> httpx2.Response:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "Provider execution requires the managed asynchronous path.",
            503,
        )


class ResponseBudget:
    def __init__(self, max_bytes: int) -> None:
        self.remaining = max_bytes


class LimitedStream(httpx2.AsyncByteStream):
    def __init__(self, stream: httpx2.AsyncByteStream, budget: ResponseBudget) -> None:
        self.stream = stream
        self.budget = budget

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self.stream:
            self.budget.remaining -= len(chunk)
            if self.budget.remaining < 0:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE,
                    "The provider exceeded the response size limit.",
                    413,
                )
            yield chunk

    async def aclose(self) -> None:
        await self.stream.aclose()


class BoundedTransport(httpx2.AsyncBaseTransport):
    def __init__(self, transport: httpx2.AsyncBaseTransport, max_bytes: int) -> None:
        self.transport = transport
        self.budget = ResponseBudget(max_bytes)

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        response = await self.transport.handle_async_request(request)
        if response.headers.get("Content-Encoding", "identity").lower() not in {"", "identity"}:
            await response.aclose()
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Bounded provider parsing requires an unencoded response.",
                503,
            )
        if not isinstance(response.stream, httpx2.AsyncByteStream):
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE, "The provider returned a synchronous stream.", 503
            )
        return httpx2.Response(
            response.status_code,
            headers=response.headers,
            extensions=response.extensions,
            stream=LimitedStream(response.stream, self.budget),
        )

    async def aclose(self) -> None:
        await self.transport.aclose()


@dataclass(frozen=True)
class SDKClients:
    sync: Any
    async_: Any
    http: httpx2.AsyncClient | None = None


@asynccontextmanager
async def provider_clients(
    definition: ProviderDefinition,
    workspace_id: str | None,
    credentials: CredentialReader,
    authorize: Callable[[], Awaitable[None]],
    *,
    transport: httpx2.AsyncBaseTransport | None = None,
    timeout_seconds: float = 120,
    max_response_bytes: int | None = None,
    discovery: bool = False,
    embedding: bool = False,
    before_send: Callable[[], Awaitable[None]] | None = None,
    model_name: str | None = None,
    data_dir: Path | None = None,
) -> AsyncIterator[SDKClients]:
    azure = definition.azure_openai if not embedding else None
    shroud = definition.shroud if not embedding else None
    cloudflare = definition.cloudflare if not embedding else None
    watsonx = definition.watsonx if not embedding else None
    iam = (
        IbmIAMToken(watsonx.iam_url, timeout_seconds, transport)
        if watsonx is not None and watsonx.auth_mode == "iam_api_key"
        else None
    )
    if azure is not None and discovery:
        raise ServiceError(
            ErrorCode.MODEL_CAPABILITY_UNSUPPORTED,
            "Azure deployment discovery requires management access; "
            "configure deployment names explicitly.",
            422,
        )
    endpoint = httpx2.URL(definition.base_url)
    ambient_names = (
        {
            line.partition(":")[0].strip()
            for line in os.environ.get("ANTHROPIC_CUSTOM_HEADERS", "").splitlines()
            if ":" in line
        }
        if definition.protocol == "anthropic_messages"
        else set()
    )

    async def before_request(request: httpx2.Request) -> None:
        path_prefix = endpoint.path.rstrip("/")
        if (request.url.scheme, request.url.host, request.url.port) != (
            endpoint.scheme,
            endpoint.host,
            endpoint.port,
        ) or not request.url.path.startswith(path_prefix + "/"):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The provider request is outside its configured endpoint.",
                403,
            )
        listing = {
            "anthropic_messages": "/v1/models",
            "google_genai": "/v1beta/models",
            "ollama_chat": "/api/tags",
            "cohere_chat": "/v1/models",
        }.get(definition.protocol, "/models")
        if definition.integration_id in {
            "chatgroq",
            "chatsarvam",
            "chatwriter",
            "chatgradient",
            "chatkserve",
            "chatxinference",
        }:
            listing = (
                "/openai/v1/models" if definition.integration_id == "chatgroq" else "/v1/models"
            )
        if cloudflare is not None and discovery:
            listing = f"/accounts/{cloudflare.account_id}/ai/models/search"
            pairs = request.url.params.multi_items()
            if (
                len(pairs) != 2
                or dict(pairs).keys() != {"page", "per_page"}
                or any(
                    not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= 10000
                    for key, value in pairs
                )
                or request.url.params["per_page"] != "100"
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "Cloudflare discovery parameters changed.", 403
                )
        if definition.integration_id == "chatseekrflow":
            listing = "/flow/pt-models"
        if watsonx is not None:
            listing = "/ml/v1/foundation_model_specs"
            if request.url.params.get("version") != watsonx.api_version:
                raise ServiceError(ErrorCode.PERMISSION_DENIED, "Watsonx API version changed.", 403)
        if definition.oci is not None and not embedding:
            suffix = "/20231130/actions/chat" if definition.protocol == "oci_chat" else "/predict"
            if (
                request.method != "POST"
                or request.url.path != path_prefix + suffix
                or request.url.query
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "OCI inference target changed.", 403
                )
            if definition.protocol == "oci_deployment":
                request.headers["route"] = "/v1/chat/completions"
        if definition.kalibr is not None and not embedding:
            if (
                request.method != "POST"
                or request.url.path != path_prefix + "/api/v1/routing/decide"
                or request.url.query
            ):
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED,
                    "Kalibr requests are restricted to explicit routing decisions.",
                    403,
                )
            body = json.loads(request.content)
            if body != {
                "goal": definition.kalibr.goal,
                "task_risk_level": "low",
                "candidate_model_ids": list(definition.kalibr.paths),
            }:
                raise ServiceError(
                    ErrorCode.PERMISSION_DENIED, "Kalibr routing candidates changed.", 403
                )
            request.headers["X-Tenant-ID"] = definition.kalibr.tenant_id
        if discovery and (request.method != "GET" or request.url.path != path_prefix + listing):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Discovery is restricted to the model listing endpoint.",
                403,
            )
        if embedding and (
            request.method != "POST" or request.url.path != path_prefix + "/embeddings"
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "Embedding requests must use the configured embedding endpoint.",
                403,
            )
        if azure is not None and (
            model_name is None
            or request.method != "POST"
            or request.url.path
            != path_prefix + f"/openai/deployments/{model_name}/chat/completions"
            or request.url.params.multi_items() != [("api-version", azure.api_version)]
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The Azure request does not match its configured deployment and API version.",
                403,
            )
        if (
            cloudflare is not None
            and not discovery
            and (
                request.url.query
                or request.method != "POST"
                or request.url.path
                != path_prefix + f"/accounts/{cloudflare.account_id}/ai/v1/chat/completions"
            )
        ):
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED, "The Cloudflare account route changed.", 403
            )
        if cloudflare is not None:
            for name in list(request.headers):
                if name.lower().startswith("cf-aig-") or name.lower() == "x-session-affinity":
                    request.headers.pop(name, None)
        if max_response_bytes is not None:
            request.headers["Accept-Encoding"] = "identity"
        await authorize()
        for name in ambient_names | {
            "Authorization",
            "X-Api-Key",
            "X-Goog-Api-Key",
            "Api-Subscription-Key",
            "Api-Key",
            "X-Shroud-Agent-Key",
            "X-Shroud-Api-Key",
            "X-Shroud-Provider",
            "X-Shroud-Model",
            "OpenAI-Organization",
            "OpenAI-Project",
        }:
            request.headers.pop(name, None)
        if shroud is not None:
            request.headers["X-Shroud-Provider"] = shroud.upstream_provider
        if definition.cloud_identity is not None and not embedding:
            from zeekagent.modules.capabilities.models.internal.integrations.cloud_identity import (
                cloud_headers,
            )

            if data_dir is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "Cloud authentication requires SDK runtime storage.",
                    503,
                )
            cloud_secret: str | None = None
            if definition.credential_ref is not None:
                cloud_value = await credentials.resolve(
                    definition.credential_ref, kind="provider_api_key", workspace_id=workspace_id
                )
                if not isinstance(cloud_value, str):
                    raise ServiceError(
                        ErrorCode.CREDENTIAL_UNAVAILABLE,
                        "Cloud identity requires a string credential.",
                        503,
                    )
                cloud_secret = cloud_value
            identity_headers = await cloud_headers(
                definition, data_dir, request, cloud_secret, authorize, timeout_seconds
            )
            await authorize()
            if (
                definition.credential_ref is not None
                and await credentials.resolve(
                    definition.credential_ref, kind="provider_api_key", workspace_id=workspace_id
                )
                != cloud_secret
            ):
                raise ServiceError(
                    ErrorCode.CREDENTIAL_UNAVAILABLE,
                    "Cloud credential changed during authentication.",
                    503,
                )
            request.headers.update(identity_headers)
        elif definition.oci is not None and not embedding:
            from zeekagent.modules.capabilities.models.internal.integrations.oci_identity import (
                sign_request,
            )

            if data_dir is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE, "OCI requires an installed SDK runtime.", 503
                )
            secret: str | None = None
            if definition.oci.auth_mode != "profile":
                if definition.credential_ref is None:
                    raise ServiceError(
                        ErrorCode.CREDENTIAL_UNAVAILABLE, "Select an OCI signing credential.", 503
                    )
                resolved = await credentials.resolve(
                    definition.credential_ref, kind="provider_api_key", workspace_id=workspace_id
                )
                if not isinstance(resolved, str):
                    raise ServiceError(
                        ErrorCode.CREDENTIAL_UNAVAILABLE,
                        "OCI requires a JSON signing credential.",
                        503,
                    )
                secret = resolved
            signed = await sign_request(
                definition, data_dir, request, secret, authorize, timeout_seconds
            )
            await authorize()
            if (
                definition.credential_ref is not None
                and await credentials.resolve(
                    definition.credential_ref, kind="provider_api_key", workspace_id=workspace_id
                )
                != secret
            ):
                raise ServiceError(
                    ErrorCode.CREDENTIAL_UNAVAILABLE, "OCI credential changed while signing.", 503
                )
            request.headers.update(signed)
        elif definition.credential_ref is not None:
            value = await credentials.resolve(
                definition.credential_ref, kind="provider_api_key", workspace_id=workspace_id
            )
            if not isinstance(value, str):
                raise ServiceError(
                    ErrorCode.CREDENTIAL_UNAVAILABLE,
                    "This provider requires a string API key credential.",
                    503,
                )
            if iam is not None:
                original = value
                value = await iam.get(original)
                await authorize()
                current = await credentials.resolve(
                    definition.credential_ref, kind="provider_api_key", workspace_id=workspace_id
                )
                if current != original:
                    raise ServiceError(
                        ErrorCode.CREDENTIAL_UNAVAILABLE,
                        "Credential changed during IAM acquisition.",
                        503,
                    )
            header = {
                "anthropic_messages": "X-Api-Key",
                "google_genai": "X-Goog-Api-Key",
            }.get(definition.protocol, "Authorization")
            if definition.integration_id == "chatsarvam" and not embedding:
                header = "Api-Subscription-Key"
            elif definition.kalibr is not None and not embedding:
                header = "X-Api-Key"
            elif azure is not None:
                header = "Api-Key"
            elif shroud is not None:
                header = "X-Shroud-Agent-Key"
                value = shroud.agent_id + ":" + value
            request.headers[header] = (
                "Bearer " + value
                if header == "Authorization" and definition.integration_id != "chatseekrflow"
                else value
            )
        elif iam is not None:
            raise ServiceError(
                ErrorCode.CREDENTIAL_UNAVAILABLE,
                "Watsonx IAM requires an API key credential reference.",
                503,
            )
        if before_send is not None:
            await before_send()

    request_authority: Callable[[httpx2.Request], Awaitable[None]] | None = before_request

    async def authorize_in_scope(request: httpx2.Request) -> None:
        if request_authority is not None:
            await request_authority(request)
            if request_authority is not None:
                return
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "The provider request scope has closed.", 403
        )

    sync_http: httpx2.Client | None = None
    async_http: httpx2.AsyncClient | None = None

    def prepare_http() -> None:
        nonlocal sync_http, async_http
        effective_transport = transport or provider_transport(definition.base_url)
        if max_response_bytes is not None:
            effective_transport = BoundedTransport(
                effective_transport,
                max_response_bytes,
            )
        sync_http = httpx2.Client(
            follow_redirects=False,
            trust_env=False,
            timeout=timeout_seconds,
            transport=RejectSynchronousTransport(),
        )
        async_http = httpx2.AsyncClient(
            follow_redirects=False,
            trust_env=False,
            timeout=timeout_seconds,
            transport=effective_transport,
            event_hooks={"request": [authorize_in_scope]},
        )

    try:
        # SSL and SDK initialization can be slow on a cold Windows profile.
        await joined_thread(prepare_http)
        assert sync_http is not None and async_http is not None
        arguments: dict[str, Any] = {
            "api_key": "zeek-managed-credential",
            "base_url": definition.base_url,
            "max_retries": 0,
            "timeout": timeout_seconds,
        }
        if discovery and definition.integration_id == "chatgroq":
            arguments["base_url"] = definition.base_url.rstrip("/") + "/openai/v1"
        elif discovery and definition.integration_id in {
            "chatsarvam",
            "chatgradient",
            "chatkserve",
            "chatxinference",
        }:
            arguments["base_url"] = definition.base_url.rstrip("/") + "/v1"
        if (definition.sdk_runtime_ref is not None and not discovery) or (
            discovery and definition.protocol == "anthropic_messages"
        ):
            yield SDKClients(None, None, async_http)
        elif azure is not None:
            openai = await joined_thread(importlib.import_module, "openai")
            arguments.pop("base_url")
            arguments.update(
                azure_endpoint=definition.base_url,
                azure_deployment=model_name,
                api_version=azure.api_version,
                azure_ad_token=None,
                organization="",
                project="",
            )
            yield await joined_thread(
                lambda: SDKClients(
                    openai.AzureOpenAI(**arguments, http_client=sync_http),
                    openai.AsyncAzureOpenAI(**arguments, http_client=async_http),
                    async_http,
                )
            )
        elif cloudflare is not None or definition.protocol in {
            "google_genai",
            "ollama_chat",
            "cohere_chat",
            "contextual_generate",
            "runpod_jobs",
            "kinetica_sql",
            "google_vertex",
            "anthropic_vertex",
            "bedrock_converse",
            "watsonx_chat",
            "oci_chat",
            "oci_deployment",
            "apple_foundation",
            "kalibr_router",
            "spendguard",
        }:
            yield SDKClients(None, None, async_http)
        elif definition.protocol == "anthropic_messages":
            anthropic = await joined_thread(importlib.import_module, "anthropic")
            headers: dict[str, Any] = {name: anthropic.Omit() for name in ambient_names}
            headers.update({"Authorization": anthropic.Omit(), "X-Api-Key": anthropic.Omit()})
            # The explicit placeholder selects API-key auth without consulting ambient tokens.
            # Only the owner transport may attach the resolved credential.
            arguments.update(webhook_key="", default_headers=headers)
            yield await joined_thread(
                lambda: SDKClients(
                    anthropic.Anthropic(**arguments, http_client=sync_http),
                    anthropic.AsyncAnthropic(**arguments, http_client=async_http),
                    async_http,
                )
            )
        else:
            openai = await joined_thread(importlib.import_module, "openai")
            arguments.update(
                admin_api_key="",
                organization="",
                project="",
                webhook_secret="",
                default_headers={
                    name: openai.Omit() for name in ("OpenAI-Organization", "OpenAI-Project")
                },
            )
            yield await joined_thread(
                lambda: SDKClients(
                    openai.OpenAI(**arguments, http_client=sync_http),
                    openai.AsyncOpenAI(**arguments, http_client=async_http),
                    async_http,
                )
            )
    finally:
        # SDK objects can outlive their request scope. Detach its job, credentials and sources
        # before the first await in cleanup, including when a request is waiting for authority.
        request_authority = None
        with CancelScope(shield=True):
            if sync_http is not None:
                sync_http.close()
            if async_http is not None:
                await async_http.aclose()
            if iam is not None:
                await iam.close()
