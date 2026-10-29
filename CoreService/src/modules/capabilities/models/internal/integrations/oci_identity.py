"""Keep OCI private keys out of inference workers and sign the exact dispatched bytes."""

import asyncio
import base64
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx2

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKEnvironments,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_models import SDKSession


async def sign_request(
    definition: ProviderDefinition,
    data_dir: Path,
    request: httpx2.Request,
    credential: str | None,
    authorize: Callable[[], Awaitable[None]],
    timeout_seconds: float,
) -> dict[str, str]:
    assert definition.oci is not None
    options = definition.oci.model_dump(mode="json")
    if options.get("config_file"):
        path = Path(options["config_file"])
        options["config_file"] = str(await asyncio.to_thread(lambda: path.expanduser().absolute()))
    result = None
    async with httpx2.AsyncClient(trust_env=False) as unused_http:
        session = SDKSession(
            SDKEnvironments(data_dir), definition, unused_http, timeout_seconds, authorize
        )
        try:
            async for frame in session.stream(
                {
                    "action": "identity",
                    "integration_id": definition.integration_id,
                    "parameters": {
                        "options": options,
                        "credential": credential,
                        "home": str(Path.home()),
                        "method": request.method,
                        "url": str(request.url),
                        "body": base64.b64encode(request.content).decode(),
                        "headers": {
                            "Content-Type": request.headers.get("content-type", "application/json")
                        },
                    },
                }
            ):
                if result is not None:
                    raise ValueError("Duplicate identity result.")
                result = frame["headers"]
        except ServiceError as error:
            if error.code == ErrorCode.PERMISSION_DENIED:
                raise
            raise ServiceError(
                ErrorCode.CREDENTIAL_UNAVAILABLE, "OCI authentication failed.", 503
            ) from error
        except Exception as error:
            raise ServiceError(
                ErrorCode.CREDENTIAL_UNAVAILABLE, "OCI authentication failed.", 503
            ) from error
        finally:
            await session.aclose()
    if not isinstance(result, dict) or not result.get("authorization", result.get("Authorization")):
        raise ServiceError(
            ErrorCode.CREDENTIAL_UNAVAILABLE, "OCI signer returned no signature.", 503
        )
    if any(not isinstance(k, str) or not isinstance(v, str) for k, v in result.items()):
        raise ServiceError(
            ErrorCode.CREDENTIAL_UNAVAILABLE, "OCI signer returned invalid headers.", 503
        )
    return result
