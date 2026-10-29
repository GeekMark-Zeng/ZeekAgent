"""Native non-OpenAI model discovery through the same authenticated worker transport."""

from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx2
from pydantic import ValidationError

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import DiscoveredModel, ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKEnvironments,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_models import SDKSession


async def discover_sdk_models(
    definition: ProviderDefinition,
    data_dir: Path,
    http: httpx2.AsyncClient,
    authorize: Callable[[], Awaitable[None]],
    timeout_seconds: float,
) -> dict[str, DiscoveredModel]:
    session = SDKSession(SDKEnvironments(data_dir), definition, http, timeout_seconds, authorize)
    models: dict[str, DiscoveredModel] = {}
    try:
        async for frame in session.stream(
            {
                "action": "discover",
                "integration_id": definition.integration_id,
                "parameters": {
                    "base_url": definition.base_url,
                    "timeout": timeout_seconds,
                    **(
                        {"watsonx": definition.watsonx.model_dump(mode="json")}
                        if definition.watsonx
                        else {}
                    ),
                },
            }
        ):
            value = frame["model"]
            for key in ("max_input_tokens", "max_output_tokens"):
                if value.get(key) == 0:
                    value[key] = None
            try:
                model = DiscoveredModel.model_validate({"kind": "discovered", **value})
            except ValidationError as error:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_UNAVAILABLE, "The native model listing is invalid.", 503
                ) from error
            if model.name in models or len(models) >= 10000:
                raise ServiceError(
                    ErrorCode.DEPENDENCY_CONFLICT, "The native model listing repeats entries.", 409
                )
            models[model.name] = model
    finally:
        await session.aclose()
    return models
