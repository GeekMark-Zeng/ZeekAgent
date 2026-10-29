"""OAuth JSON responses are bounded without imposing a lifetime quota on MCP SSE streams."""

import httpx2
import pytest

from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.mcp.internal.integrations.oauth_http import OAuthTransport


@pytest.mark.parametrize(
    "path, limited", [("/.well-known/oauth-authorization-server", True), ("/mcp", False)]
)
async def test_oauth_body_limit_applies_to_the_selected_response_kind(path, limited):
    transport = OAuthTransport(
        httpx2.MockTransport(lambda request: httpx2.Response(200, content=b"123456789")),
        4,
        "https://example.com/mcp",
    )
    async with httpx2.AsyncClient(transport=transport) as client:
        if limited:
            with pytest.raises(ServiceError) as error:
                await client.get("https://example.com" + path)
            assert error.value.status_code == 413
        else:
            assert (await client.get("https://example.com" + path)).content == b"123456789"
