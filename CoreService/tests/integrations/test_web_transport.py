"""Verify connection pinning, TLS host identity, and bounded asynchronous web responses."""

import asyncio

import httpcore
import httpx
import pytest

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.web.internal.integrations.web_transport import (
    CheckedBackend,
    CheckedTransport,
    WebClient,
    normalize_url,
)


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "https://user:password@example.test/",
        "http://example.test/space here",
        "http://[fe80::1%25eth0]/",
        "https://example.test\\path",
    ],
)
def test_unsupported_or_ambiguous_urls_are_rejected(url):
    with pytest.raises(ServiceError) as error:
        normalize_url(url)
    assert error.value.code == ErrorCode.INVALID_REQUEST


def test_url_identity_normalizes_host_and_removes_fragment():
    assert normalize_url("HTTPS://Example.Test:443/page#section") == "https://example.test/page"


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "::ffff:127.0.0.1", "64:ff9b::a00:1"],
)
async def test_public_fetch_cannot_connect_to_private_dns_answers(address):
    calls = []

    async def resolve(host, port):
        return [address]

    class Backend(httpcore.AsyncNetworkBackend):
        async def connect_tcp(self, *args, **kwargs):
            calls.append(args)
            raise AssertionError("A blocked address must never be contacted.")

    with pytest.raises(ServiceError) as error:
        await CheckedBackend(False, resolver=resolve, backend=Backend()).connect_tcp(
            "public.test", 443
        )
    assert error.value.code == ErrorCode.PERMISSION_DENIED
    assert calls == []


async def test_checked_ip_is_used_once_while_tls_and_host_keep_the_original_hostname():
    connections, names, writes, lookups = [], [], [], []

    async def resolve(host, port):
        lookups.append((host, port))
        return ["127.0.0.1", "8.8.8.8"]

    class Stream(httpcore.AsyncMockStream):
        async def start_tls(self, *args, **kwargs):
            names.append(kwargs["server_hostname"])
            return self

        async def write(self, data, **kwargs):
            writes.append(data)

    class Backend(httpcore.AsyncNetworkBackend):
        async def connect_tcp(self, host, port, **kwargs):
            connections.append((host, port))
            return Stream([b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\n\r\nok"])

    transport = CheckedTransport(
        False, backend=CheckedBackend(False, resolver=resolve, backend=Backend())
    )
    result = await WebClient(10, transport=transport).request("GET", "https://public.test/page")
    assert result.data == b"ok"
    assert connections == [("8.8.8.8", 443)]
    assert lookups == [("public.test", 443)]
    assert names == ["public.test"]
    assert b"Host: public.test\r\n" in b"".join(writes)


class Stream(httpx.AsyncByteStream):
    def __init__(self, *, block=False):
        self.started = asyncio.Event()
        self.closed = False
        self.block = block

    async def __aiter__(self):
        self.started.set()
        yield b"123"
        if self.block:
            await asyncio.Event().wait()
        yield b"456"

    async def aclose(self):
        self.closed = True


@pytest.mark.parametrize("encoded", [False, True])
async def test_response_limits_and_encodings_fail_closed_and_release_stream(encoded):
    stream = Stream()
    seen = []

    def respond(request):
        seen.append(request)
        return httpx.Response(
            200, headers={"Content-Encoding": "gzip"} if encoded else {}, stream=stream
        )

    with pytest.raises(ServiceError) as error:
        await WebClient(5, transport=httpx.MockTransport(respond)).request(
            "GET", "https://public.test/"
        )
    assert error.value.code == (
        ErrorCode.DEPENDENCY_UNAVAILABLE if encoded else ErrorCode.PAYLOAD_TOO_LARGE
    )
    assert seen[0].headers["Accept-Encoding"] == "identity"
    assert stream.closed
    assert stream.started.is_set() is (not encoded)


async def test_redirect_does_not_follow_or_download_the_redirect_body():
    stream = Stream()
    seen = []

    def respond(request):
        seen.append(request)
        return httpx.Response(
            302,
            headers={"Location": "http://127.0.0.1/private", "Content-Encoding": "gzip"},
            stream=stream,
        )

    result = await WebClient(1, transport=httpx.MockTransport(respond)).request(
        "GET", "https://public.test/"
    )
    assert result.status_code == 302
    assert result.location == "http://127.0.0.1/private"
    assert result.data == b""
    assert len(seen) == 1
    assert not stream.started.is_set()
    assert stream.closed


async def test_cancellation_releases_the_underlying_response():
    stream = Stream(block=True)
    client = WebClient(
        100, transport=httpx.MockTransport(lambda request: httpx.Response(200, stream=stream))
    )
    task = asyncio.create_task(client.request("GET", "https://public.test/"))
    await stream.started.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert stream.closed


async def test_authorization_is_rechecked_after_dns_before_connecting():
    checks = []

    async def resolve(host, port):
        checks.append("dns")
        return ["8.8.8.8"]

    async def authorize():
        checks.append("permission")
        raise ServiceError(ErrorCode.PERMISSION_DENIED, "The target grant was revoked.", 403)

    class Backend(httpcore.AsyncNetworkBackend):
        async def connect_tcp(self, *args, **kwargs):
            checks.append("connection")
            raise AssertionError("Revoked permission must prevent a connection.")

    with pytest.raises(ServiceError):
        await CheckedBackend(
            False, resolver=resolve, backend=Backend(), authorize=authorize
        ).connect_tcp("example.test", 443)
    assert checks == ["dns", "permission"]
