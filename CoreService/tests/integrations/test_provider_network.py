"""Provider networking follows the user's proxy without trusting ambient TLS or SDK settings."""

import asyncio
import urllib.request
import weakref

import httpx2
import pytest

from tests.integrations.test_models import binding
from tests.integrations.test_models import credentials as credentials
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.provider_clients import (
    provider_clients,
)
from zeekagent.modules.capabilities.models.internal.integrations.provider_network import (
    provider_proxy,
)


async def test_closed_sdk_client_releases_the_finished_jobs_authorization(credentials):
    calls = []

    async def authorize():
        calls.append(True)

    auth = weakref.ref(authorize)
    transport = httpx2.MockTransport(
        lambda _: httpx2.Response(200, json={"object": "list", "data": []})
    )
    async with provider_clients(
        binding("openai_chat").provider,
        None,
        credentials,
        authorize,
        discovery=True,
        transport=transport,
    ) as clients:
        assert (await clients.async_.models.list()).data == []
    del authorize
    assert clients.http.is_closed and calls == [True]
    assert auth() is None, "Keeping the closed SDK must not keep the finished job alive"


async def test_closing_the_request_scope_during_authorization_cancels_the_pending_send(credentials):
    entered, release = asyncio.Event(), asyncio.Event()
    sent = []

    async def authorize():
        entered.set()
        await release.wait()

    async def receive(request):
        sent.append(request.url.path)
        return httpx2.Response(200)

    provider = binding("openai_chat").provider
    async with provider_clients(
        provider,
        None,
        credentials,
        authorize,
        discovery=True,
        transport=httpx2.MockTransport(receive),
    ) as clients:
        pending = asyncio.create_task(clients.http.get(provider.base_url + "/models"))
        await asyncio.wait_for(entered.wait(), 2)
    release.set()
    with pytest.raises(ServiceError) as rejected:
        await pending
    assert rejected.value.status_code == 403 and not sent


async def test_model_discovery_reaches_the_configured_endpoint_through_the_system_proxy(
    credentials, monkeypatch
):
    received = []

    async def respond(reader, writer):
        received.append(await reader.readuntil(b"\r\n\r\n"))
        body = b'{"object":"list","data":[{"id":"discovered-model"}]}'
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nConnection: close\r\n"
            + f"Content-Length: {len(body)}\r\n\r\n".encode()
            + body
        )
        await writer.drain()
        writer.close()
        await writer.wait_closed()

    server = await asyncio.start_server(respond, "127.0.0.1", 0)
    proxy = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"http": proxy})
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host: False)
    monkeypatch.setenv("SSL_CERT_FILE", "must-not-be-loaded.pem")
    definition = binding("openai_chat").provider.model_copy(
        update={"base_url": "http://provider.example.invalid/v1"}
    )
    authorized = []

    async def authorize():
        authorized.append(True)

    async with server:
        async with provider_clients(
            definition,
            None,
            credentials,
            authorize,
            discovery=True,
            max_response_bytes=4096,
            timeout_seconds=2,
        ) as clients:
            page = await clients.async_.models.list()
    assert [model.id for model in page.data] == ["discovered-model"]
    assert authorized == [True]
    assert len(received) == 1
    assert received[0].startswith(b"GET http://provider.example.invalid/v1/models ")


@pytest.mark.parametrize(
    "endpoint", ["http://127.0.0.1:11434", "http://[::1]:11434", "http://localhost"]
)
def test_local_providers_never_go_through_a_system_proxy(monkeypatch, endpoint):
    monkeypatch.setattr(urllib.request, "getproxies", lambda: {"all": "http://proxy.test:8080"})
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host: False)
    assert provider_proxy(endpoint) is None


def test_proxy_bypass_and_scheme_specific_route_are_preserved(monkeypatch):
    monkeypatch.setattr(
        urllib.request,
        "getproxies",
        lambda: {"https": "http://secure-proxy.test:8080", "all": "http://proxy.test:8080"},
    )
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host: host == "internal.test")
    assert provider_proxy("https://internal.test/v1") is None
    assert provider_proxy("https://model.test/v1") == "http://secure-proxy.test:8080"


def test_invalid_proxy_does_not_leak_its_credentials_or_fall_back_to_direct(monkeypatch):
    monkeypatch.setattr(
        urllib.request, "getproxies", lambda: {"https": "ftp://private-user:private-key@proxy.test"}
    )
    monkeypatch.setattr(urllib.request, "proxy_bypass", lambda host: False)
    with pytest.raises(ServiceError) as caught:
        provider_proxy("https://model.test/v1")
    assert caught.value.details == {"reason": "invalid_system_proxy"}
    assert "private" not in str(caught.value)
