"""Explicit cloud identity sources, separate from model protocol configuration."""

from pathlib import Path
from typing import Annotated, Literal, Self

from pydantic import Field, model_validator

from zeekagent.domain.models import StrictModel
from zeekagent.domain.provider_integrations import SDKRuntimeRef
from zeekagent.domain.resources import NonemptyString

CloudIdentityMode = Literal[
    "azure_cli",
    "azure_client_secret",
    "azure_managed_identity",
    "google_adc",
    "google_service_account",
    "aws_profile",
    "aws_keys",
    "databricks_profile",
    "databricks_oauth",
]


class CloudIdentityOptions(StrictModel):
    mode: CloudIdentityMode
    sdk_runtime_ref: SDKRuntimeRef | None = Field(default=None, exclude_if=lambda v: v is None)
    tenant_id: NonemptyString | None = Field(default=None, exclude_if=lambda v: v is None)
    client_id: NonemptyString | None = Field(default=None, exclude_if=lambda v: v is None)
    profile: NonemptyString | None = Field(default=None, exclude_if=lambda v: v is None)
    config_path: NonemptyString | None = Field(default=None, exclude_if=lambda v: v is None)
    credentials_path: NonemptyString | None = Field(default=None, exclude_if=lambda v: v is None)
    scope: Annotated[str, Field(pattern=r"^https://[^\s]+/\.default$")] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )
    authority: Annotated[str, Field(pattern=r"^[a-z0-9][a-z0-9.-]+$")] | None = Field(
        default=None, exclude_if=lambda v: v is None
    )

    @model_validator(mode="after")
    def mode_options(self) -> Self:
        for value in (self.config_path, self.credentials_path):
            if value is not None and not (
                Path(value).is_absolute() or value.startswith(("~/", "~\\"))
            ):
                raise ValueError(
                    "Cloud identity paths must be absolute or relative to the user's home."
                )
        allowed = {
            "azure_cli": {"tenant_id", "scope", "config_path"},
            "azure_client_secret": {"tenant_id", "client_id", "scope", "authority"},
            "azure_managed_identity": {"client_id", "scope"},
            "google_adc": {"config_path"},
            "google_service_account": set(),
            "aws_profile": {"profile", "config_path", "credentials_path"},
            "aws_keys": set(),
            "databricks_profile": {"profile", "config_path"},
            "databricks_oauth": {"client_id"},
        }[self.mode] | {"mode", "sdk_runtime_ref"}
        if set(self.model_dump(mode="json")) - allowed:
            raise ValueError("Cloud identity options contain fields unused by the selected mode.")
        if self.mode in {"azure_cli", "azure_client_secret"} and self.tenant_id is None:
            raise ValueError("This Azure identity mode requires an explicit tenant.")
        if self.mode in {"azure_client_secret", "databricks_oauth"} and self.client_id is None:
            raise ValueError("This identity mode requires an explicit client ID.")
        return self


def identity_runtime(mode: str) -> str:
    return {
        "azure": "azureaichatcompletionsmodel",
        "google": "chatvertexai",
        "aws": "chatbedrock",
        "databricks": "chatdatabricks",
    }[mode.split("_", 1)[0]]


def secret_identity(mode: str) -> bool:
    return mode in {"azure_client_secret", "google_service_account", "aws_keys", "databricks_oauth"}
