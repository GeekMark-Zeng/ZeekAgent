"""Read only the Anthropic catalog through the service-owned discovery transport."""

from collections.abc import AsyncIterator
from typing import Any

import httpx2
from langchain_core.exceptions import ModelConnectionError, ModelError, ModelTimeoutError

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition

# Match the wire version of the pinned Anthropic SDK without importing its inference stack.
_VERSION = "2026-10-21"


def _invalid() -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_UNAVAILABLE, "The Anthropic model listing is incomplete.", 503
    )


async def anthropic_catalog(
    definition: ProviderDefinition, http: httpx2.AsyncClient
) -> AsyncIterator[dict[str, Any]]:
    url = definition.base_url.rstrip("/") + "/v1/models"
    after: str | None = None
    cursors: set[str] = set()
    pages: set[tuple[str, ...]] = set()
    while True:
        try:
            response = await http.get(
                url,
                headers={"anthropic-version": _VERSION, "accept": "application/json"},
                params={"after_id": after} if after else None,
            )
            response.raise_for_status()
        except httpx2.TimeoutException as error:
            raise ModelTimeoutError("Model listing timed out.") from error
        except httpx2.RequestError as error:
            raise ModelConnectionError("Model listing failed.") from error
        except httpx2.HTTPStatusError as error:
            raise ModelError("Model listing was rejected.") from error
        try:
            page = response.json()
        except ValueError as error:
            raise _invalid() from error
        if not isinstance(page, dict) or not isinstance(page.get("data"), list):
            raise _invalid()
        ids: list[str] = []
        for item in page["data"]:
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
                raise _invalid()
            ids.append(item["id"])
            yield item
        more = page.get("has_more")
        after = page.get("last_id")
        if more is False or (more is None and not after):
            return
        if (more is not None and more is not True) or not isinstance(after, str) or not after:
            raise _invalid()
        if after in cursors or tuple(ids) in pages:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Provider discovery repeated a pagination cursor.",
                409,
            )
        if not ids:
            raise _invalid()
        pages.add(tuple(ids))
        cursors.add(after)
