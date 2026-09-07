"""Pin outbound connections to checked addresses and keep redirects under caller control."""

import asyncio
import ipaddress
import socket
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpcore
import httpx

from zeekagent.domain.errors import ErrorCode, ServiceError

Resolver = Callable[[str, int], Awaitable[list[str]]]
Authorization = Callable[[], Awaitable[None]]


def normalize_url(value: str) -> str:
    if (
        len(value) > 8192
        or any(char.isspace() or ord(char) < 32 for char in value)
        or "\\" in value
    ):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "Use a bounded HTTP URL without whitespace.", 422
        )
    try:
        parts = urlsplit(value)
        url = httpx.URL(value)
        if (
            url.scheme not in {"http", "https"}
            or not url.host
            or "@" in parts.netloc
            or "%" in url.host
        ):
            raise ValueError("Unsupported target")
        if url.port is not None and not 1 <= url.port <= 65535:
            raise ValueError("Invalid port")
    except (ValueError, httpx.InvalidURL):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST, "Use an absolute HTTP URL without credentials.", 422
        ) from None
    return str(url.copy_with(fragment=None))


def public_address(value: str) -> bool:
    address = ipaddress.ip_address(value)
    if not address.is_global or address.is_multicast:
        return False
    if isinstance(address, ipaddress.IPv6Address):
        if address.ipv4_mapped is not None:
            return public_address(str(address.ipv4_mapped))
        if address.sixtofour is not None:
            return public_address(str(address.sixtofour))
        if address.teredo is not None:
            return all(public_address(str(item)) for item in address.teredo)
        if address in ipaddress.ip_network("64:ff9b::/96"):
            return public_address(str(ipaddress.IPv4Address(address.packed[-4:])))
    return True


async def resolve_addresses(host: str, port: int) -> list[str]:
    values = await asyncio.get_running_loop().getaddrinfo(
        host, port, type=socket.SOCK_STREAM, proto=socket.IPPROTO_TCP
    )
    return list(dict.fromkeys(str(item[4][0]) for item in values))


class CheckedBackend(httpcore.AsyncNetworkBackend):
    def __init__(
        self,
        allow_private: bool,
        *,
        resolver: Resolver = resolve_addresses,
        backend: httpcore.AsyncNetworkBackend | None = None,
        authorize: Authorization | None = None,
    ) -> None:
        self.allow_private, self.resolve = allow_private, resolver
        self.backend = backend or httpcore.AnyIOBackend()
        self.authorize = authorize

    async def connect_tcp(
        self,
        host: str,
        port: int,
        timeout: float | None = None,  # noqa: ASYNC109
        local_address: str | None = None,
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        addresses = await self.resolve(host, port)
        checked = []
        for value in addresses:
            address = ipaddress.ip_address(value)
            if address.is_multicast or address.is_unspecified:
                continue
            if self.allow_private or public_address(value):
                checked.append(value)
        if not checked:
            raise ServiceError(
                ErrorCode.PERMISSION_DENIED,
                "The target resolves to a network address outside this request's permission.",
                403,
            )
        last_error: Exception | None = None
        for candidate in checked[:8]:
            try:
                if self.authorize is not None:
                    await self.authorize()
                # HTTPCore retains the original host for TLS/SNI and HTTP Host; DNS is not repeated.
                return await self.backend.connect_tcp(
                    candidate,
                    port,
                    timeout=timeout,
                    local_address=local_address,
                    socket_options=socket_options,
                )
            except (httpcore.ConnectError, httpcore.ConnectTimeout) as error:
                last_error = error
        assert last_error is not None
        raise last_error

    async def connect_unix_socket(
        self,
        path: str,
        timeout: float | None = None,  # noqa: ASYNC109
        socket_options: Any = None,
    ) -> httpcore.AsyncNetworkStream:
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "Web tools cannot open local sockets.", 403)

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class CoreResponseStream(httpx.AsyncByteStream):
    def __init__(self, response: httpcore.Response) -> None:
        self.response = response

    async def __aiter__(self) -> AsyncIterator[bytes]:
        async for chunk in self.response.aiter_stream():
            yield chunk

    async def aclose(self) -> None:
        await self.response.aclose()


class CheckedTransport(httpx.AsyncBaseTransport):
    def __init__(self, allow_private: bool, *, backend: httpcore.AsyncNetworkBackend | None = None):
        self.pool = httpcore.AsyncConnectionPool(
            ssl_context=httpcore.default_ssl_context(),
            network_backend=backend or CheckedBackend(allow_private),
            retries=0,
            max_connections=1,
            max_keepalive_connections=0,
        )

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        response = await self.pool.handle_async_request(
            httpcore.Request(
                method=request.method,
                url=httpcore.URL(
                    scheme=request.url.raw_scheme,
                    host=request.url.raw_host,
                    port=request.url.port,
                    target=request.url.raw_path,
                ),
                headers=request.headers.raw,
                content=request.stream,
                extensions=request.extensions,
            )
        )
        return httpx.Response(
            response.status,
            headers=response.headers,
            stream=CoreResponseStream(response),
            extensions=response.extensions,
        )

    async def aclose(self) -> None:
        await self.pool.aclose()


@dataclass(frozen=True)
class WebResponse:
    url: str
    status_code: int
    media_type: str
    encoding: str
    data: bytes
    location: str | None = None


class WebClient:
    def __init__(
        self,
        max_bytes: int,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        authorize: Authorization | None = None,
    ) -> None:
        self.max_bytes, self.transport = max_bytes, transport
        self.authorize = authorize

    async def request(
        self,
        method: str,
        url: str,
        *,
        allow_private: bool = False,
        headers: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
    ) -> WebResponse:
        url = normalize_url(url)
        if self.authorize is not None:
            await self.authorize()
        async with asyncio.timeout(30):
            async with httpx.AsyncClient(
                transport=self.transport
                or CheckedTransport(
                    allow_private, backend=CheckedBackend(allow_private, authorize=self.authorize)
                ),
                trust_env=False,
                follow_redirects=False,
                timeout=30,
            ) as client:
                async with client.stream(
                    method,
                    url,
                    headers={
                        "Accept-Encoding": "identity",
                        "User-Agent": "ZeekAgent/0.1",
                        **(headers or {}),
                    },
                    json=body,
                ) as response:
                    if (
                        not response.is_redirect
                        and response.headers.get("content-encoding", "identity").lower()
                        != "identity"
                    ):
                        raise ServiceError(
                            ErrorCode.DEPENDENCY_UNAVAILABLE,
                            "The server did not provide an identity-encoded response.",
                            503,
                        )
                    data = bytearray()
                    if not response.is_redirect:
                        async for chunk in response.aiter_bytes():
                            if len(data) + len(chunk) > self.max_bytes:
                                raise ServiceError(
                                    ErrorCode.PAYLOAD_TOO_LARGE,
                                    "The remote response exceeded its byte limit.",
                                    413,
                                )
                            data.extend(chunk)
                    return WebResponse(
                        url,
                        response.status_code,
                        response.headers.get("content-type", "application/octet-stream")
                        .split(";", 1)[0]
                        .lower(),
                        response.encoding or "utf-8",
                        bytes(data),
                        response.headers.get("location"),
                    )
