"""IBM IAM credentials are scoped, refreshed, bounded, and never echoed on failure."""

import httpx2
import pytest

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.capabilities.models.internal.integrations.ibm_iam import IbmIAMToken


async def test_iam_caches_same_key_and_refreshes_rotated_credentials():
    sent = []

    def respond(request):
        sent.append(request)
        return httpx2.Response(200, json={"access_token": f"token-{len(sent)}", "expires_in": 3600})

    issuer = IbmIAMToken("https://iam.example.test/token", 5, httpx2.MockTransport(respond))
    try:
        assert await issuer.get("first-key") == "token-1"
        assert await issuer.get("first-key") == "token-1"
        assert await issuer.get("rotated-key") == "token-2"
        assert len(sent) == 2
        assert all(r.url.host == "iam.example.test" and r.method == "POST" for r in sent)
    finally:
        await issuer.close()


async def test_iam_short_lived_token_is_refreshed_before_reuse():
    sent = []

    def respond(request):
        sent.append(request)
        return httpx2.Response(200, json={"access_token": str(len(sent)), "expires_in": 10})

    issuer = IbmIAMToken("https://iam.example.test/token", 5, httpx2.MockTransport(respond))
    try:
        assert await issuer.get("key") == "1"
        assert await issuer.get("key") == "2"
    finally:
        await issuer.close()


@pytest.mark.parametrize(
    "raw",
    [
        httpx2.Response(401, text="private-key"),
        httpx2.Response(302, headers={"location": "https://elsewhere.test"}),
        httpx2.Response(200, json={"access_token": "private-key", "expires_in": True}),
        httpx2.Response(200, json={"access_token": "private-key", "expires_in": -1}),
        httpx2.Response(
            200, json={"access_token": "private-key", "expires_in": 60, "token_type": "Other"}
        ),
        httpx2.Response(200, content=b"x" * 65537),
    ],
)
async def test_iam_rejects_invalid_results_without_exposing_credentials(raw):
    issuer = IbmIAMToken(
        "https://iam.example.test/token", 5, httpx2.MockTransport(lambda request: raw)
    )
    try:
        with pytest.raises(ServiceError) as failure:
            await issuer.get("private-key")
        assert failure.value.code == ErrorCode.CREDENTIAL_UNAVAILABLE
        assert "private-key" not in str(failure.value)
    finally:
        await issuer.close()
