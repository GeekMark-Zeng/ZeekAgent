"""Read the official account model catalog without inventing executable profiles."""

import httpx2

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import DiscoveredModel, ProviderDefinition


def invalid_listing() -> ServiceError:
    return ServiceError(
        ErrorCode.DEPENDENCY_UNAVAILABLE, "The Cloudflare model listing is invalid.", 503
    )


async def discover_cloudflare_models(
    definition: ProviderDefinition, http: httpx2.AsyncClient
) -> dict[str, DiscoveredModel]:
    assert definition.cloudflare is not None
    url = definition.base_url + f"/accounts/{definition.cloudflare.account_id}/ai/models/search"
    models: dict[str, DiscoveredModel] = {}
    seen: set[tuple[str, ...]] = set()
    for page in range(1, 10001):
        response = await http.get(url, params={"page": page, "per_page": 100})
        if response.status_code != 200:
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "Cloudflare model discovery failed.",
                503,
                retryable=response.status_code == 429 or response.status_code >= 500,
                details={"upstream_status": response.status_code},
            )
        try:
            value = response.json()
        except ValueError as error:
            raise invalid_listing() from error
        if (
            not isinstance(value, dict)
            or value.get("success") is not True
            or value.get("errors")
            or not isinstance(value.get("result"), list)
        ):
            raise invalid_listing()
        rows = value["result"]
        names = []
        for row in rows:
            if not isinstance(row, dict) or not isinstance(row.get("name"), str) or not row["name"]:
                raise invalid_listing()
            name = row["name"]
            names.append(name)
            # UUIDs and task labels are not executable model IDs or proof of model capabilities.
            models[name] = DiscoveredModel(kind="discovered", name=name)
        marker = tuple(sorted(names))
        if names and (len(set(names)) != len(names) or marker in seen):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT, "Cloudflare model discovery repeated a page.", 409
            )
        seen.add(marker)
        if len(models) > 10000:
            raise ServiceError(ErrorCode.PAYLOAD_TOO_LARGE, "The model catalog is too large.", 413)
        info = value.get("result_info")
        last_page = None
        if info is not None:
            if not isinstance(info, dict):
                raise invalid_listing()
            if "page" in info and (type(info["page"]) is not int or info["page"] != page):
                raise invalid_listing()
            if "count" in info and (type(info["count"]) is not int or info["count"] != len(rows)):
                raise invalid_listing()
            if "total_pages" in info:
                last_page = info["total_pages"]
                if type(last_page) is not int or last_page < 0 or (rows and last_page < page):
                    raise invalid_listing()
        if not rows:
            if last_page is not None and page < last_page:
                raise invalid_listing()
            return models
        if last_page is not None and page >= last_page:
            return models
        # Without pagination metadata, request until empty; the server may cap per_page.
    raise ServiceError(ErrorCode.PAYLOAD_TOO_LARGE, "The model catalog has too many pages.", 413)
