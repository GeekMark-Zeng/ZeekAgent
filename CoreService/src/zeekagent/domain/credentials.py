"""Write-only credential input and public metadata without secret values."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator

from zeekagent.domain.configuration import WriteScope
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.resources import Resource, _nonnullable_schema

CredentialKind = Literal[
    "provider_api_key", "mcp_token", "mcp_oauth", "search_api_key", "github_token"
]
CredentialStatus = Literal[
    "available", "system_keyring_unavailable", "env_missing", "unavailable", "revoked"
]
NonemptySecret = Annotated[SecretStr, Field(min_length=1)]


class OAuthTokenValue(StrictModel):
    access_token: NonemptySecret
    refresh_token: NonemptySecret | None = Field(
        default=None, json_schema_extra=_nonnullable_schema
    )
    expires_at: datetime | None = Field(default=None, json_schema_extra=_nonnullable_schema)
    scopes: list[str] = Field(default_factory=list)

    @field_validator("expires_at")
    @classmethod
    def expiration_has_timezone(cls, value: datetime | None) -> datetime | None:
        if value is not None and value.utcoffset() is None:
            raise ValueError("OAuth expiration requires an explicit timezone.")
        return value


class KeyringCredentialCreate(StrictModel):
    source: Literal["system_keyring"]
    kind: CredentialKind
    write_scope: WriteScope
    label: str = ""
    secret: NonemptySecret | OAuthTokenValue = Field(json_schema_extra={"writeOnly": True})

    @field_validator("secret", mode="before")
    @classmethod
    def provided_token_fields_are_not_null(cls, value: object) -> object:
        # Native token storage can use None internally; public JSON must omit absent values.
        if isinstance(value, dict) and any(
            field in value and value[field] is None for field in ("refresh_token", "expires_at")
        ):
            raise ValueError("Omit absent OAuth fields instead of setting them to null.")
        if (
            isinstance(value, dict)
            and "expires_at" in value
            and not isinstance(value["expires_at"], str)
        ):
            raise ValueError("OAuth expiration must be a date-time string.")
        return value


class EnvironmentCredentialCreate(StrictModel):
    source: Literal["env"]
    kind: CredentialKind
    write_scope: WriteScope
    label: str = ""
    env_var: Annotated[str, Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")]


CredentialCreate = Annotated[
    KeyringCredentialCreate | EnvironmentCredentialCreate, Field(discriminator="source")
]


class Credential(Resource):
    source: Literal["system_keyring", "env"]
    kind: CredentialKind
    label: str = ""
    env_var: str | None = None
    status: CredentialStatus
    diagnostics: list[Diagnostic] = Field(default_factory=list)
