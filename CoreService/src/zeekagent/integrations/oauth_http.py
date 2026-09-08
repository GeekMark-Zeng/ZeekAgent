"""Bound native OAuth traffic and keep credentials on the selected protocol endpoints."""

from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
from contextlib import aclosing
from urllib.parse import parse_qs, urlsplit

import httpx2
from mcp.client.auth import OAuthClientProvider

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.mcp import HttpConnectionConfig, http_endpoint
from zeekagent.integrations.oauth_storage import NativeOAuthStorage


def require_secure_endpoint(target: str, source: str) -> None:
    original, parsed = urlsplit(source), urlsplit(http_endpoint(target))
    if parsed.scheme != "https" and not (
        original.scheme == "http"
        and (parsed.hostname, parsed.port) == (original.hostname, original.port)
    ):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "OAuth discovery cannot downgrade transport security.", 403
        )


class BoundedStream(httpx2.AsyncByteStream):
    def __init__(self, stream: httpx2.AsyncByteStream, limit: int):
        self.stream, self.limit = stream, limit

    async def __aiter__(self) -> AsyncIterator[bytes]:
        size = 0
        async for chunk in self.stream:
            size += len(chunk)
            if size > self.limit:
                raise ServiceError(
                    ErrorCode.PAYLOAD_TOO_LARGE, "The OAuth response exceeded its byte limit.", 413
                )
            yield chunk

    async def aclose(self) -> None:
        await self.stream.aclose()


class OAuthTransport(httpx2.AsyncBaseTransport):
    def __init__(
        self, inner: httpx2.AsyncBaseTransport | None, limit: int, resource_url: str | None = None
    ):
        self.inner = inner or httpx2.AsyncHTTPTransport()
        self.owned, self.limit = inner is None, limit
        self.resource_url = resource_url

    async def handle_async_request(self, request: httpx2.Request) -> httpx2.Response:
        response = await self.inner.handle_async_request(request)
        if (
            self.resource_url
            and request.method == "GET"
            and request.url == httpx2.URL(self.resource_url)
            and not request.headers.get("content-type", "").startswith(
                "application/x-www-form-urlencoded"
            )
        ):
            return response
        if not isinstance(response.stream, httpx2.AsyncByteStream):
            raise TypeError("OAuth transport requires an asynchronous response stream.")
        return httpx2.Response(
            response.status_code,
            headers=response.headers,
            extensions=response.extensions,
            stream=BoundedStream(response.stream, self.limit),
        )

    async def aclose(self) -> None:
        if self.owned:
            await self.inner.aclose()


class GuardedOAuth(httpx2.Auth):
    def __init__(
        self,
        provider: OAuthClientProvider,
        definition: HttpConnectionConfig,
        storage: NativeOAuthStorage,
        authorize: Callable[[], Awaitable[None]],
    ):
        self.provider, self.definition, self.storage, self.authorize = (
            provider,
            definition,
            storage,
            authorize,
        )

    def validate(self, outgoing: httpx2.Request, initial: httpx2.Request) -> None:
        target = http_endpoint(str(outgoing.url))
        require_secure_endpoint(target, self.definition.url)
        metadata = self.provider.context.oauth_metadata
        auth = self.definition.auth
        if auth.type != "oauth2":
            raise ServiceError(ErrorCode.PERMISSION_DENIED, "The server no longer uses OAuth.", 403)
        token_url = str(metadata.token_endpoint) if metadata and metadata.token_endpoint else None
        if auth.token_url and token_url and token_url != auth.token_url:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The discovered OAuth token endpoint differs from the configured endpoint.",
                403,
            )
        protected = "authorization" in outgoing.headers or outgoing.headers.get(
            "content-type", ""
        ).startswith("application/x-www-form-urlencoded")
        if protected and target not in {str(initial.url), token_url, auth.token_url}:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "OAuth credentials cannot be sent to this endpoint.",
                403,
            )

    async def async_auth_flow(
        self, request: httpx2.Request
    ) -> AsyncGenerator[httpx2.Request, httpx2.Response]:
        async with aclosing(self.provider.async_auth_flow(request)) as flow:
            outgoing = await anext(flow)
            while True:
                await self.authorize()
                auth = self.definition.auth
                if (
                    auth.type == "oauth2"
                    and auth.token_url
                    and self.provider.context.oauth_metadata is None
                    and outgoing.headers.get("content-type", "").startswith(
                        "application/x-www-form-urlencoded"
                    )
                    and parse_qs(outgoing.content.decode()).get("grant_type", [None])[0]
                    in {"authorization_code", "refresh_token"}
                ):
                    outgoing.url = httpx2.URL(auth.token_url)
                    outgoing.headers["Host"] = outgoing.url.netloc.decode("ascii")
                self.validate(outgoing, request)
                self.storage.pending_metadata = self.provider.context.oauth_metadata
                response = yield outgoing
                try:
                    outgoing = await flow.asend(response)
                except StopAsyncIteration:
                    return
