"""Use Tavily's native tool with controlled I/O and an asynchronous Brave API adapter."""

import importlib
import json
from typing import Any, Literal, cast
from urllib.parse import urlencode

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.web_tools import WebSearchInput
from zeekagent.modules.capabilities.web.internal.integrations.web_content import response_object
from zeekagent.modules.capabilities.web.internal.integrations.web_transport import WebClient
from zeekagent.modules.contracts.api.threads import joined_thread

SEARCH_ENDPOINTS = {
    "tavily": "https://api.tavily.com/search",
    "brave": "https://api.search.brave.com/res/v1/web/search",
}


async def search_web(
    provider: Literal["tavily", "brave"], key: str, request: WebSearchInput, client: WebClient
) -> dict[str, Any]:
    if provider == "tavily":
        web_tavily = await joined_thread(
            importlib.import_module,
            "zeekagent.modules.capabilities.web.internal.integrations.web_tavily",
        )

        return cast(dict[str, Any], await web_tavily.search_tavily(key, request, client))
    url = (
        SEARCH_ENDPOINTS["brave"]
        + "?"
        + urlencode({"q": request.query, "count": request.max_results, "text_decorations": "false"})
    )
    response = await client.request(
        "GET", url, headers={"X-Subscription-Token": key, "Accept": "application/json"}
    )
    if response.status_code != 200:
        raise ServiceError(
            ErrorCode.DEPENDENCY_UNAVAILABLE,
            "Brave rejected the search request.",
            503,
            details={"upstream_status": response.status_code},
        )
    value = response_object(response.data)
    web = value.get("web", {})
    if not isinstance(web, dict) or not isinstance(web.get("results", []), list):
        raise ValueError("The Brave web result collection is invalid.")
    results = web.get("results", [])
    if any(not isinstance(item, dict) or not isinstance(item.get("url"), str) for item in results):
        raise ValueError("The Brave result requires an object with a URL.")
    return {
        "query": request.query,
        "results": [
            {
                "title": item.get("title", ""),
                "url": item["url"],
                "content": item.get("description", ""),
            }
            for item in results
        ],
        "usage": value.get("usage"),
        "provider_response": value,
    }


def search_bytes(value: dict[str, Any]) -> bytes:
    return json.dumps(value, ensure_ascii=True, allow_nan=False).encode("utf-8")
