"""Write-only credential input and public metadata without secret values."""

from datetime import datetime
from typing import Annotated, Literal

from pydantic import Field, SecretStr

from zeekagent.domain.configuration import WriteScope
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.resources import Resource

CredentialKind = Literal[
    "provider_api_key", "mcp_token", "mcp_oauth", "search_api_key", "github_token"
]
CredentialStatus = Literal[
    "available", "system_keyring_unavailable", "env_missing", "unavailable", "revoked"
]
NonemptySecret = Annotated[SecretStr, Field(min_length=1)]


class OAuthTokenValue(StrictModel):
    access_token: NonemptySecret
    refresh_token: NonemptySecret | None = None
    expires_at: datetime | None = None
    scopes: list[str] = Field(default_factory=list)


class KeyringCredentialCreate(StrictModel):
    source: Literal["system_keyring"]
    kind: CredentialKind
    write_scope: WriteScope
    label: str = ""
    secret: NonemptySecret | OAuthTokenValue = Field(json_schema_extra={"writeOnly": True})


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
