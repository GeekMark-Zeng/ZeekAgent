"""Native Tavily and Brave preserve controlled transport, provider usage, and failures."""

import json

import httpx
import pytest

from zeekagent.domain.errors import ServiceError
from zeekagent.domain.web_tools import WebSearchInput
from zeekagent.modules.capabilities.web.internal.integrations.web_content import (
    readable_text,
    response_object,
)
from zeekagent.modules.capabilities.web.internal.integrations.web_search import (
    SEARCH_ENDPOINTS,
    search_web,
)
from zeekagent.modules.capabilities.web.internal.integrations.web_transport import WebClient


@pytest.mark.parametrize("provider", ["tavily", "brave"])
async def test_search_wire_uses_explicit_key_and_retains_provider_usage(provider):
    seen = []

    def respond(request):
        seen.append(request)
        item = {"url": "https://example.com/page", "title": "Page"}
        return httpx.Response(
            200,
            json=(
                {
                    "query": "native graphs",
                    "results": [{**item, "content": "summary"}],
                    "usage": {"credits": 1},
                }
                if provider == "tavily"
                else {"web": {"results": [{**item, "description": "summary"}]}}
            ),
        )

    result = await search_web(
        provider,
        "private-key",
        WebSearchInput(query="native graphs", max_results=3),
        WebClient(4096, transport=httpx.MockTransport(respond)),
    )
    assert len(seen) == 1
    assert str(seen[0].url).split("?")[0] == SEARCH_ENDPOINTS[provider]
    assert result["results"] == [
        {"url": "https://example.com/page", "title": "Page", "content": "summary"}
    ]
    if provider == "tavily":
        body = json.loads(seen[0].content)
        assert body["query"] == "native graphs"
        assert body["max_results"] == 3 and body["include_usage"] is True
        assert body["search_depth"] == "basic"
        assert "private-key" not in seen[0].content.decode()
        assert seen[0].headers["Authorization"] == "Bearer private-key"
        assert result["usage"] == {"credits": 1}
    else:
        assert seen[0].url.params["count"] == "3"
        assert seen[0].headers["X-Subscription-Token"] == "private-key"
        assert result["usage"] is None


async def test_native_tavily_empty_results_are_a_successful_search():
    result = await search_web(
        "tavily",
        "key",
        WebSearchInput(query="nothing"),
        WebClient(
            4096,
            transport=httpx.MockTransport(
                lambda _: httpx.Response(
                    200, json={"query": "nothing", "results": [], "usage": {"credits": 1}}
                )
            ),
        ),
    )
    assert result == {"query": "nothing", "results": [], "usage": {"credits": 1}}


@pytest.mark.parametrize("provider", ["tavily", "brave"])
async def test_search_never_follows_redirects_or_exposes_response_errors(provider):
    seen = []

    def respond(request):
        seen.append(request)
        return httpx.Response(
            302, headers={"Location": "https://other.example/secret"}, text="private-key"
        )

    with pytest.raises(ServiceError) as caught:
        await search_web(
            provider,
            "private-key",
            WebSearchInput(query="test"),
            WebClient(4096, transport=httpx.MockTransport(respond)),
        )
    assert len(seen) == 1
    assert "private-key" not in caught.value.message
    assert caught.value.details["upstream_status"] == 302


@pytest.mark.parametrize("data", [b'{"a":1,"a":2}', b'{"value":NaN}', b'{"value":1e999}', b"[]"])
def test_response_object_rejects_ambiguous_or_nonfinite_json(data):
    with pytest.raises(ValueError):
        response_object(data)


def test_html_content_excludes_executable_and_hidden_content():
    data = b"<h1>Title &amp; text</h1><script>secret()</script><style>hidden</style><p>Body</p>"
    assert readable_text(data, "text/html", "utf-8") == "Title & text\n\nBody"
    assert readable_text(b"\x00\x01", "application/octet-stream", "utf-8") is None
