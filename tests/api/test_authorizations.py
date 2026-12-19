"""Native OAuth registration, PKCE, and single-use callbacks through the public service API."""

import asyncio
import base64
import hashlib
import json
from datetime import timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import httpx2
import pytest
from fastmcp import FastMCP
from fastmcp.utilities.asgi_transport import StreamingASGITransport
from mcp.shared.exceptions import MCPError
from pydantic import SecretStr

from tests.api.contracts import assert_design_schema
from tests.persistence.test_credentials import MemoryVault
from tests.session_seeds import seed_session
from zeekagent.adapters.engines.langgraph.execution.internal.application.job_approvals import (
    JobSuspended,
)
from zeekagent.config import AppSettings
from zeekagent.domain.credentials import OAuthTokenValue
from zeekagent.domain.serialization import utc_now
from zeekagent.service.bootstrap import create_app


class OAuthServer:
    def __init__(self):
        self.requests = []
        self.registration = None
        self.challenge = None
        self.fail_exchange = False
        self.access_token = "native-access"
        self.refreshes = 0
        self.backend = None
        self.authorization_url = "https://example.com/authorize"
        self.discovery = True

    async def handle_async(self, request):
        if (
            request.url.path == "/mcp"
            and request.method == "POST"
            and request.headers.get("authorization") == "Bearer " + self.access_token
        ):
            self.requests.append(request)
            return await self.backend.handle_async_request(request)
        return self.handle(request)

    def handle(self, request):
        self.requests.append(request)
        path = request.url.path
        if path.startswith("/.well-known/") and not self.discovery:
            return httpx2.Response(404)
        if path == "/mcp":
            return (
                httpx2.Response(200, json={})
                if request.headers.get("authorization") == "Bearer " + self.access_token
                else httpx2.Response(
                    401,
                    headers={
                        "WWW-Authenticate": 'Bearer resource_metadata="https://example.com/.well-known/oauth-protected-resource"'
                    },
                )
            )
        if path == "/.well-known/oauth-protected-resource":
            return httpx2.Response(
                200,
                json={
                    "resource": "https://example.com/mcp",
                    "authorization_servers": ["https://example.com/"],
                    "scopes_supported": ["read"],
                },
            )
        if path == "/.well-known/oauth-authorization-server":
            return httpx2.Response(
                200,
                json={
                    "issuer": "https://example.com/",
                    "authorization_endpoint": self.authorization_url,
                    "token_endpoint": "https://example.com/token",
                    "registration_endpoint": "https://example.com/register",
                    "response_types_supported": ["code"],
                    "grant_types_supported": ["authorization_code", "refresh_token"],
                    "code_challenge_methods_supported": ["S256"],
                    "token_endpoint_auth_methods_supported": ["none"],
                    "authorization_response_iss_parameter_supported": True,
                },
            )
        if path == "/register":
            self.registration = json.loads(request.content)
            return httpx2.Response(
                201, json={**self.registration, "client_id": "registered-client"}
            )
        if path in {"/token", "/custom/token"}:
            values = parse_qs(request.content.decode())
            if values["grant_type"] == ["refresh_token"]:
                assert values["refresh_token"] == ["native-refresh"]
                self.refreshes += 1
                self.access_token = "refreshed-access"
                return httpx2.Response(
                    200,
                    json={
                        "access_token": self.access_token,
                        "token_type": "Bearer",
                        "expires_in": 3600,
                    },
                )
            assert values["grant_type"] == ["authorization_code"]
            assert values["code"] == ["test-code"]
            verifier = values["code_verifier"][0]
            assert len(verifier) >= 43
            challenge = (
                base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
                .decode()
                .rstrip("=")
            )
            assert challenge == self.challenge
            assert values["redirect_uri"] == self.registration["redirect_uris"]
            if self.fail_exchange:
                raise httpx2.ReadError("The exchange response was lost.")
            return httpx2.Response(
                200,
                json={
                    "access_token": "native-access",
                    "refresh_token": "native-refresh",
                    "token_type": "Bearer",
                    "expires_in": 3600,
                    "scope": "read write",
                },
            )
        raise AssertionError(f"Unexpected OAuth target: {request.method} {request.url}")


@pytest.fixture
async def oauth_api(tmp_path):
    provider = OAuthServer()
    server = FastMCP("OAuth protocol backend")

    @server.tool
    def ping() -> str:
        """Return a liveness reply."""
        return "ready"

    remote = server.http_app(path="/mcp", stateless_http=True, json_response=True)
    provider.backend = StreamingASGITransport(remote)
    entered, stop = asyncio.Event(), asyncio.Event()

    async def serve():
        async with remote.router.lifespan_context(remote), provider.backend:
            entered.set()
            await stop.wait()

    owner = asyncio.create_task(serve())
    await asyncio.wait_for(entered.wait(), 5)
    app = create_app(
        AppSettings(data_dir=tmp_path),
        start_executor=False,
        oauth_transport=httpx2.MockTransport(provider.handle_async),
        mcp_transport=httpx2.MockTransport(provider.handle_async),
    )
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://127.0.0.1:8765"
        ) as client,
    ):
        app.state.credentials.vault = MemoryVault()
        created = await client.post(
            "/api/v1/mcp-servers",
            json={
                "name": "oauth",
                "enabled": True,
                "write_scope": {"scope": "user"},
                "connection": {
                    "transport": "streamable_http",
                    "url": "https://example.com/mcp",
                    "auth": {"type": "oauth2"},
                },
            },
            headers={"Idempotency-Key": "server"},
        )
        assert created.status_code == 201, created.text
        try:
            yield app, client, created.json(), provider
        finally:
            stop.set()
            await owner


async def begin(fixture):
    app, client, server, provider = fixture
    response = await client.post(
        f"/api/v1/mcp-servers/{server['id']}/authorizations",
        json={"scopes": ["write"]},
        headers={"Idempotency-Key": "authorization"},
    )
    assert response.status_code == 201, response.text
    assert_design_schema("Authorization", response.json())
    for _ in range(500):
        current = await client.get(response.headers["Location"])
        value = current.json()
        if value["authorization_url"] is not None or value["status"] != "pending":
            break
        await asyncio.sleep(0.01)
    assert value["status"] == "pending" and value["authorization_url"], value
    query = parse_qs(urlsplit(value["authorization_url"]).query)
    assert query["code_challenge_method"] == ["S256"]
    assert set(query["scope"][0].split()) == {"read", "write"}
    provider.challenge = query["code_challenge"][0]
    return value, query["state"][0]


async def test_native_oauth_pkce_callback_persists_tokens_and_rejects_replay(oauth_api):
    app, client, _, provider = oauth_api
    value, state = await begin(oauth_api)
    callback = urlsplit(value["callback_url"]).path
    assert (await client.get(f"/api/v1/mcp-servers/{value['server_id']}")).json()[
        "authorization_status"
    ] == "pending"
    invalid = await client.get(callback, params={"state": "wrong", "code": "test-code"})
    assert invalid.status_code == 403
    assert not [request for request in provider.requests if request.url.path == "/token"]
    result = await client.get(
        callback, params={"state": state, "code": "test-code", "iss": "https://example.com/"}
    )
    assert result.status_code == 200, result.text
    assert result.json()["status"] == "authorized"
    assert_design_schema("OAuthCallbackResult", result.json())
    assert (
        result.headers["cache-control"] == "no-store"
        and result.headers["referrer-policy"] == "no-referrer"
    )
    current = (await client.get(f"/api/v1/authorizations/{value['id']}")).json()
    assert current["status"] == "authorized" and current["credential_ref"]
    assert (await client.get(f"/api/v1/mcp-servers/{value['server_id']}")).json()[
        "authorization_status"
    ] == "authorized"
    token = await app.state.credentials.resolve(
        current["credential_ref"], kind="mcp_oauth", workspace_id=None
    )
    assert token["access_token"] == "native-access" and token["refresh_token"] == "native-refresh"
    assert "native-access" not in result.text + json.dumps(current)
    replay = await client.get(
        callback, params={"state": state, "code": "test-code", "iss": "https://example.com/"}
    )
    assert replay.status_code == 409
    assert len([request for request in provider.requests if request.url.path == "/token"]) == 1


async def test_denial_finishes_transaction_without_token_exchange(oauth_api):
    _, client, _, provider = oauth_api
    value, state = await begin(oauth_api)
    result = await client.get(
        urlsplit(value["callback_url"]).path,
        params={
            "state": state,
            "error": "access_denied",
            "error_description": "untrusted description",
        },
    )
    assert result.status_code == 200 and result.json()["status"] == "denied", result.text
    assert "untrusted description" not in result.text
    assert not [request for request in provider.requests if request.url.path == "/token"]


async def test_lost_token_exchange_response_is_not_retried(oauth_api):
    _, client, _, provider = oauth_api
    provider.fail_exchange = True
    value, state = await begin(oauth_api)
    url = urlsplit(value["callback_url"]).path
    params = {"state": state, "code": "test-code", "iss": "https://example.com/"}
    result = await client.get(url, params=params)
    assert result.status_code == 200 and result.json()["status"] == "failed", result.text
    assert (await client.get(url, params=params)).status_code == 409
    assert len([request for request in provider.requests if request.url.path == "/token"]) == 1


async def test_missing_keyring_prevents_any_oauth_network_request(oauth_api):
    app, client, server, provider = oauth_api
    app.state.credentials.vault.accessible = False
    response = await client.post(
        f"/api/v1/mcp-servers/{server['id']}/authorizations",
        json={},
        headers={"Idempotency-Key": "missing-keyring"},
    )
    assert response.status_code == 503 and provider.requests == []


async def test_mcp_connection_uses_saved_oauth_refreshes_once_and_honors_revocation(oauth_api):
    from tests.api.test_approvals import decide

    app, client, server, provider = oauth_api
    value, state = await begin(oauth_api)
    result = await client.get(
        urlsplit(value["callback_url"]).path,
        params={"state": state, "code": "test-code", "iss": "https://example.com/"},
    )
    assert result.status_code == 200 and result.json()["status"] == "authorized"
    authorization = await app.state.authorizations.get(value["id"])
    session = (
        await seed_session(
            client,
            json={"workspace_id": None, "execution_mode": "trusted_local"},
            headers={"Idempotency-Key": "session"},
        )
    ).json()
    response = await client.post(
        f"/api/v1/mcp-servers/{server['id']}/connections",
        json={"session_id": session["id"], "execution_context": {"mode": "trusted_local"}},
        headers={"Idempotency-Key": "connection"},
    )
    assert response.status_code == 201, response.text
    lease = await app.state.jobs.claim_next({"mcp_connection"})
    with pytest.raises(JobSuspended):
        await app.state.mcp_connections.execute(lease)
    job = await app.state.jobs.get(lease.job.id)
    approval = await app.state.approvals.get(job.approval_ids[0])
    assert (await decide(client, approval)).status_code == 200
    lease = await app.state.jobs.claim_next({"mcp_connection"})
    connected = await app.state.mcp_connections.execute(lease)
    await app.state.jobs.finish(lease, "succeeded", result=connected)
    actor = app.state.mcp_connections.live[connected.connection_id]
    assert "ready" in str((await actor.invoke("ping", {}, "first")).content)
    current = await app.state.credentials.get(authorization.credential_ref)
    await app.state.credentials.replace_secret(
        current.id,
        OAuthTokenValue(
            access_token=SecretStr("native-access"),
            refresh_token=SecretStr("native-refresh"),
            expires_at=utc_now() - timedelta(seconds=60),
            scopes=["read", "write"],
        ),
        kind="mcp_oauth",
        workspace_id=None,
        version=current.version,
    )
    assert "ready" in str((await actor.invoke("ping", {}, "refresh")).content)
    assert provider.refreshes == 1
    token = await app.state.credentials.resolve(current.id, kind="mcp_oauth", workspace_id=None)
    assert (
        token["access_token"] == "refreshed-access" and token["refresh_token"] == "native-refresh"
    )
    latest = await app.state.credentials.get(current.id)
    await app.state.credentials.revoke(current.id, latest.version)
    count = len(provider.requests)
    with pytest.raises(MCPError):
        await actor.invoke("ping", {}, "revoked")
    assert len(provider.requests) == count


async def test_callback_rejects_duplicate_and_ambiguous_parameters_without_consuming_state(
    oauth_api,
):
    _, client, _, provider = oauth_api
    value, state = await begin(oauth_api)
    url = urlsplit(value["callback_url"]).path
    for params in [
        [("state", state), ("state", state), ("code", "test-code")],
        {"state": state, "code": "", "error": "access_denied"},
        {"state": state, "code": "test-code", "error": "access_denied"},
    ]:
        response = await client.get(url, params=params)
        assert response.status_code == 422, response.text
    assert not [request for request in provider.requests if request.url.path == "/token"]
    response = await client.get(url, params={"state": state, "error": "access_denied"})
    assert response.status_code == 200 and response.json()["status"] == "denied"


async def test_expired_authorization_rejects_callback_without_exchange(oauth_api, monkeypatch):
    from zeekagent.adapters.engines.langgraph.execution.internal.application import (
        authorizations as module,
    )

    app, client, _, provider = oauth_api
    value, state = await begin(oauth_api)
    current = await app.state.authorizations.get(value["id"])
    monkeypatch.setattr(module, "utc_now", lambda: current.expires_at + timedelta(seconds=1))
    response = await client.get(
        urlsplit(value["callback_url"]).path, params={"state": state, "code": "test-code"}
    )
    assert response.status_code == 410, response.text
    assert (await app.state.authorizations.get(value["id"])).status == "expired"
    assert not [request for request in provider.requests if request.url.path == "/token"]


async def test_shutdown_invalidates_pending_transaction_and_stable_callback_can_be_reused(
    oauth_api,
):
    app, client, server, _ = oauth_api
    value, state = await begin(oauth_api)
    await app.state.authorizations.shutdown()
    assert (await app.state.authorizations.get(value["id"])).status == "failed"
    response = await client.get(
        urlsplit(value["callback_url"]).path, params={"state": state, "code": "test-code"}
    )
    assert response.status_code == 409
    created = await client.post(
        f"/api/v1/mcp-servers/{server['id']}/authorizations",
        json={},
        headers={"Idempotency-Key": "new-owner"},
    )
    assert created.status_code == 201, created.text
    assert created.json()["id"] != value["id"]
    assert created.json()["callback_url"] == value["callback_url"]


async def test_disabling_server_cancels_its_pending_authorization(oauth_api):
    app, client, server, provider = oauth_api
    value, state = await begin(oauth_api)
    response = await client.patch(
        f"/api/v1/mcp-servers/{server['id']}",
        json={"enabled": False},
        headers={"If-Match": f'"{server["version"]}"'},
    )
    assert response.status_code == 200, response.text
    assert (await app.state.authorizations.get(value["id"])).status == "failed"
    assert (
        await client.get(
            urlsplit(value["callback_url"]).path, params={"state": state, "code": "test-code"}
        )
    ).status_code == 409
    assert not [request for request in provider.requests if request.url.path == "/token"]


async def test_renaming_server_preserves_pending_oauth_transaction(oauth_api):
    app, client, server, _ = oauth_api
    value, _ = await begin(oauth_api)
    response = await client.patch(
        f"/api/v1/mcp-servers/{server['id']}",
        json={"name": "renamed"},
        headers={"If-Match": f'"{server["version"]}"'},
    )
    assert response.status_code == 200, response.text
    assert (await app.state.authorizations.get(value["id"])).status == "pending"


async def test_server_delete_requires_resolving_pending_oauth(oauth_api):
    _, client, server, _ = oauth_api
    value, _ = await begin(oauth_api)
    response = await client.delete(
        f"/api/v1/mcp-servers/{server['id']}", headers={"If-Match": f'"{server["version"]}"'}
    )
    assert response.status_code == 409, response.text
    assert value["id"] in response.json()["error"]["details"]["referenced_by"]


async def test_oauth_will_not_publish_a_downgraded_authorization_url(oauth_api):
    app, client, server, provider = oauth_api
    provider.authorization_url = "http://example.com/authorize"
    created = await client.post(
        f"/api/v1/mcp-servers/{server['id']}/authorizations",
        json={},
        headers={"Idempotency-Key": "downgrade"},
    )
    assert created.status_code == 201, created.text
    for _ in range(500):
        value = await app.state.authorizations.get(created.json()["id"])
        if value.status != "pending":
            break
        await asyncio.sleep(0.01)
    assert value.status == "failed" and value.authorization_url is None
    assert not [request for request in provider.requests if request.url.path == "/token"]


async def test_pending_oauth_capacity_is_enforced_across_servers(oauth_api):
    app, client, server, _ = oauth_api
    app.state.authorizations.settings.oauth.pending_authorizations = 1
    await begin(oauth_api)
    other = await client.post(
        "/api/v1/mcp-servers",
        json={
            "name": "other",
            "enabled": True,
            "write_scope": {"scope": "user"},
            "connection": server["connection"],
        },
        headers={"Idempotency-Key": "other-server"},
    )
    assert other.status_code == 201, other.text
    response = await client.post(
        f"/api/v1/mcp-servers/{other.json()['id']}/authorizations",
        json={},
        headers={"Idempotency-Key": "second"},
    )
    assert response.status_code == 429, response.text


async def test_explicit_oauth_endpoints_work_with_a_preregistered_client_without_discovery(
    oauth_api,
):
    app, client, server, provider = oauth_api
    provider.discovery = False
    definition = {
        **server["connection"],
        "auth": {
            "type": "oauth2",
            "client_id": "registered-client",
            "scopes": ["read"],
            "authorization_url": "https://auth.example.com/custom/auth?audience=example",
            "token_url": "https://auth.example.com/custom/token",
        },
    }
    changed = await client.patch(
        f"/api/v1/mcp-servers/{server['id']}",
        json={"connection": definition},
        headers={"If-Match": f'"{server["version"]}"'},
    )
    assert changed.status_code == 200, changed.text
    value, state = await begin((app, client, changed.json(), provider))
    parsed = urlsplit(value["authorization_url"])
    assert parsed.hostname == "auth.example.com" and parsed.path == "/custom/auth"
    assert parse_qs(parsed.query)["audience"] == ["example"]
    provider.registration = {"redirect_uris": parse_qs(parsed.query)["redirect_uri"]}
    result = await client.get(
        urlsplit(value["callback_url"]).path, params={"state": state, "code": "test-code"}
    )
    assert result.status_code == 200 and result.json()["status"] == "authorized", result.text
    assert not [request for request in provider.requests if request.url.path == "/register"]
    token_request = next(
        request for request in provider.requests if request.url.path == "/custom/token"
    )
    assert (
        token_request.url.host == "auth.example.com"
        and token_request.headers["host"] == "auth.example.com"
    )


async def test_oauth_endpoint_secret_is_rejected_before_configuration_is_written(oauth_api):
    _, client, server, provider = oauth_api
    definition = {
        **server["connection"],
        "auth": {
            "type": "oauth2",
            "authorization_url": "https://example.com/authorize?client_secret=must-not-store",
        },
    }
    response = await client.patch(
        f"/api/v1/mcp-servers/{server['id']}",
        json={"connection": definition},
        headers={"If-Match": f'"{server["version"]}"'},
    )
    assert response.status_code == 422 and "must-not-store" not in response.text
    assert (await client.get(f"/api/v1/mcp-servers/{server['id']}")).json()["connection"] == server[
        "connection"
    ]
    assert provider.requests == []
