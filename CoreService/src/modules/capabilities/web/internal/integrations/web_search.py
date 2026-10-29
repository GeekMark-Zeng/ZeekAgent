"""Use Tavily's native tool with controlled I/O and an asynchronous Brave API adapter."""

import json
from typing import Any, Literal
from urllib.parse import urlencode

from langchain_core.tools import ToolException
from langchain_tavily import TavilySearch
from langchain_tavily._utilities import TavilySearchAPIWrapper
from pydantic import PrivateAttr

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.web_tools import WebSearchInput
from zeekagent.modules.capabilities.web.internal.integrations.web_content import response_object
from zeekagent.modules.capabilities.web.internal.integrations.web_transport import WebClient

SEARCH_ENDPOINTS = {
    "tavily": "https://api.tavily.com/search",
    "brave": "https://api.search.brave.com/res/v1/web/search",
}


class ControlledTavilyAPI(TavilySearchAPIWrapper):
    """Adapt the documented api_wrapper hook without changing Tavily's tool argument handling."""

    _client: WebClient = PrivateAttr()
    _response: dict[str, Any] | None = PrivateAttr(default=None)

    def __init__(self, client: WebClient, key: str) -> None:
        # The native before-validator stringifies inputs before SecretStr validation.
        super().__init__(tavily_api_key=key)  # type: ignore[arg-type]
        self._client = client

    async def raw_results_async(self, query: str, *args: Any, **kwargs: Any) -> dict[str, Any]:
        if args:
            raise ValueError("Use the native tool's named search parameters.")
        response = await self._client.request(
            "POST",
            SEARCH_ENDPOINTS["tavily"],
            headers={
                "Authorization": "Bearer " + self.tavily_api_key.get_secret_value(),
                "X-Client-Source": "langchain-tavily",
            },
            body={
                "query": query,
                **{key: value for key, value in kwargs.items() if value is not None},
            },
        )
        if response.status_code != 200:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Tavily rejected the search request.",
                503,
                details={"upstream_status": response.status_code},
            )
        self._response = response_object(response.data)
        return self._response

    def empty_response(self) -> dict[str, Any] | None:
        return (
            self._response
            if self._response is not None and self._response.get("results") == []
            else None
        )


async def search_web(
    provider: Literal["tavily", "brave"], key: str, request: WebSearchInput, client: WebClient
) -> dict[str, Any]:
    if provider == "tavily":
        wrapper = ControlledTavilyAPI(client, key)
        tool = TavilySearch(
            api_wrapper=wrapper,
            max_results=request.max_results,
            search_depth="basic",
            include_images=False,
            include_answer=False,
            include_raw_content=False,
            include_usage=True,
            handle_tool_error=False,
        )
        try:
            value = await tool.ainvoke({"query": request.query})
        except ToolException:
            value = wrapper.empty_response()
            if value is None:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                    "Tavily did not return a valid search result.",
                    503,
                ) from None
        if not isinstance(value, dict) or "error" in value:
            error = value.get("error") if isinstance(value, dict) else None
            if isinstance(error, ServiceError):
                raise error
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Tavily did not return a valid search result.",
                503,
            )
        return value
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
