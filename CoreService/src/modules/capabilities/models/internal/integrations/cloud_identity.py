"""Acquire native cloud headers through a separate owned authentication worker."""

import asyncio
import base64
import os
from collections.abc import Awaitable, Callable
from pathlib import Path

import httpx2

from zeekagent.domain.cloud_identity import identity_runtime
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.providers import ProviderDefinition
from zeekagent.modules.capabilities.models.internal.integrations.sdk_environments import (
    SDKEnvironments,
)
from zeekagent.modules.capabilities.models.internal.integrations.sdk_models import SDKSession


def absolute_identity_path(value: str) -> str:
    return str(Path(value).expanduser().absolute())


def identity_environment(mode: str) -> dict[str, str]:
    names = {"APPDATA", "LOCALAPPDATA"}
    names |= {
        "azure_cli": {"AZURE_CONFIG_DIR"},
        "azure_managed_identity": {
            "IDENTITY_ENDPOINT",
            "IDENTITY_HEADER",
            "IDENTITY_SERVER_THUMBPRINT",
            "MSI_ENDPOINT",
            "MSI_SECRET",
            "IMDS_ENDPOINT",
            "AZURE_POD_IDENTITY_AUTHORITY_HOST",
            "AZURE_AUTHORITY_HOST",
            "AZURE_TENANT_ID",
            "AZURE_CLIENT_ID",
            "AZURE_FEDERATED_TOKEN_FILE",
        },
        "google_adc": {
            "GOOGLE_APPLICATION_CREDENTIALS",
            "CLOUDSDK_CONFIG",
            "GOOGLE_CLOUD_QUOTA_PROJECT",
        },
        "aws_profile": {
            "AWS_CONFIG_FILE",
            "AWS_PROFILE",
            "AWS_DEFAULT_PROFILE",
            "AWS_SHARED_CREDENTIALS_FILE",
            "AWS_ACCESS_KEY_ID",
            "AWS_SECRET_ACCESS_KEY",
            "AWS_SESSION_TOKEN",
            "AWS_WEB_IDENTITY_TOKEN_FILE",
            "AWS_ROLE_ARN",
            "AWS_ROLE_SESSION_NAME",
            "AWS_CONTAINER_CREDENTIALS_FULL_URI",
            "AWS_CONTAINER_CREDENTIALS_RELATIVE_URI",
            "AWS_CONTAINER_AUTHORIZATION_TOKEN",
            "AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE",
        },
        "databricks_profile": {"DATABRICKS_CONFIG_FILE"},
    }.get(mode, set())
    environment = {name: os.environ[name] for name in names if os.environ.get(name)}
    paths = {
        "APPDATA",
        "LOCALAPPDATA",
        "AZURE_CONFIG_DIR",
        "GOOGLE_APPLICATION_CREDENTIALS",
        "CLOUDSDK_CONFIG",
        "AWS_CONFIG_FILE",
        "AWS_SHARED_CREDENTIALS_FILE",
        "AWS_WEB_IDENTITY_TOKEN_FILE",
        "AWS_CONTAINER_AUTHORIZATION_TOKEN_FILE",
        "DATABRICKS_CONFIG_FILE",
        "AZURE_FEDERATED_TOKEN_FILE",
    }
    for name in paths & environment.keys():
        environment[name] = absolute_identity_path(environment[name])
    return environment


async def cloud_headers(
    definition: ProviderDefinition,
    data_dir: Path,
    request: httpx2.Request,
    credential: str | None,
    authorize: Callable[[], Awaitable[None]],
    timeout_seconds: float,
) -> dict[str, str]:
    identity = definition.cloud_identity
    assert identity is not None
    options = identity.model_dump(mode="json")
    for key in ("config_path", "credentials_path"):
        if options.get(key):
            options[key] = await asyncio.to_thread(absolute_identity_path, options[key])
    identifier = identity_runtime(identity.mode)
    reference = identity.sdk_runtime_ref
    if reference is None:
        reference = definition.sdk_runtime_ref
        identifier = definition.integration_id or identifier
    auth_definition = definition.model_copy(
        update={"sdk_runtime_ref": reference, "integration_id": identifier}
    )
    parameters = {
        "cloud": options,
        "credential": credential,
        "home": str(Path.home()),
        "environment": identity_environment(identity.mode),
        "target_base_url": definition.base_url,
    }
    if identity.mode.startswith("aws_"):
        assert definition.bedrock is not None
        parameters.update(
            region=definition.bedrock.region,
            method=request.method,
            url=str(request.url),
            body=base64.b64encode(request.content).decode(),
            headers={"Content-Type": request.headers.get("content-type", "application/json")},
        )
    result = None
    async with httpx2.AsyncClient(trust_env=False) as unused_http:
        session = SDKSession(
            SDKEnvironments(data_dir),
            auth_definition,
            unused_http,
            min(timeout_seconds, 30),
            authorize,
        )
        try:
            async for frame in session.stream(
                {"action": "identity", "integration_id": identifier, "parameters": parameters}
            ):
                if result is not None:
                    raise ValueError("Duplicate cloud authentication result.")
                result = frame["headers"]
        except ServiceError as error:
            if error.code == ErrorCode.PERMISSION_DENIED:
                raise
            raise ServiceError(
                ErrorCode.CREDENTIAL_UNAVAILABLE,
                "Cloud authentication failed; check the selected identity and SDK runtime.",
                503,
            ) from error
        finally:
            await session.aclose()
    allowed = {
        "authorization",
        "host",
        "content-type",
        "content-length",
        "x-amz-date",
        "x-amz-security-token",
        "x-amz-content-sha256",
        "x-goog-user-project",
    }
    if not isinstance(result, dict) or any(
        not isinstance(k, str)
        or not isinstance(v, str)
        or (
            k.lower() not in allowed
            and not (
                identity.mode.startswith("databricks_") and k.lower().startswith("x-databricks-")
            )
        )
        for k, v in result.items()
    ):
        raise ServiceError(
            ErrorCode.CREDENTIAL_UNAVAILABLE, "Cloud authentication returned invalid headers.", 503
        )
    if not any(k.lower() == "authorization" and v for k, v in result.items()):
        raise ServiceError(
            ErrorCode.CREDENTIAL_UNAVAILABLE,
            "Cloud authentication returned no token or signature.",
            503,
        )
    return result
