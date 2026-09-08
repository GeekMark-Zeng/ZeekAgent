"""Explicit MCP transports and credential references for managed server definitions."""

import re
from typing import Annotated, ClassVar, Literal, Self
from urllib.parse import urlsplit

from pydantic import Field, StrictBool, field_validator, model_validator

from zeekagent.domain.configuration import ResourceSource, WriteScope
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.resources import NonemptyString, Page, PatchModel, Resource

ENV_REFERENCE = re.compile(r"\$(?:\{([A-Za-z_][A-Za-z0-9_]*)\}|([A-Za-z_][A-Za-z0-9_]*))")


def http_endpoint(value: str) -> str:
    url = urlsplit(value)
    if (
        url.scheme not in {"http", "https"}
        or not url.hostname
        or url.username is not None
        or url.password is not None
        or url.fragment
        or any(character.isspace() for character in value)
        or (url.port is not None and not 1 <= url.port <= 65535)
    ):
        raise ValueError("Use an HTTP(S) endpoint without embedded credentials or a fragment.")
    return value


class NoMcpAuth(StrictModel):
    type: Literal["none"] = "none"


class BearerMcpAuth(StrictModel):
    type: Literal["bearer"] = "bearer"
    credential_ref: NonemptyString


class OAuthMcpAuth(StrictModel):
    type: Literal["oauth2"] = "oauth2"
    credential_ref: NonemptyString | None = None
    scopes: list[str] = Field(default_factory=list)
    client_id: str | None = Field(default=None, exclude_if=lambda value: value is None)
    authorization_url: str | None = Field(default=None, exclude_if=lambda value: value is None)
    token_url: str | None = Field(default=None, exclude_if=lambda value: value is None)
    pkce: StrictBool = True

    @model_validator(mode="after")
    def require_pkce(self) -> Self:
        if not self.pkce:
            raise ValueError("MCP OAuth requires PKCE.")
        for url in (self.authorization_url, self.token_url):
            if url is not None:
                http_endpoint(url)
        return self


McpAuth = Annotated[NoMcpAuth | BearerMcpAuth | OAuthMcpAuth, Field(discriminator="type")]


class StdioConnectionConfig(StrictModel):
    transport: Literal["stdio"] = "stdio"
    command: NonemptyString
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    cwd: str | None = Field(default=None, exclude_if=lambda value: value is None)
    execution_mode: Literal["trusted_local", "isolated"]
    trusted_host: StrictBool = False

    @field_validator("env")
    @classmethod
    def environment_references(cls, values: dict[str, str]) -> dict[str, str]:
        if any(
            not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", name) or not ENV_REFERENCE.fullmatch(value)
            for name, value in values.items()
        ):
            raise ValueError("MCP environment values must reference system environment variables.")
        return values

    @model_validator(mode="after")
    def process_arguments(self) -> Self:
        if any("\x00" in value for value in [self.command, *self.args, self.cwd or ""]):
            raise ValueError("MCP process arguments cannot contain NUL.")
        return self


class HttpConnectionConfig(StrictModel):
    transport: Literal["streamable_http", "sse"]
    url: str
    headers: dict[str, str] = Field(default_factory=dict)
    auth: McpAuth

    _url = field_validator("url")(http_endpoint)

    @model_validator(mode="after")
    def header_credentials(self) -> Self:
        for name, value in self.headers.items():
            if not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", name) or any(
                c in value for c in "\r\n\x00"
            ):
                raise ValueError("Invalid MCP HTTP header.")
            sensitive = name.lower() in {
                "authorization",
                "proxy-authorization",
                "cookie",
                "x-api-key",
                "api-key",
            }
            reference = re.sub(r"^(?:Bearer|Basic|Token)[ \t]+", "", value, flags=re.IGNORECASE)
            if sensitive and not ENV_REFERENCE.fullmatch(reference):
                raise ValueError(
                    "Authentication headers must use environment or credential references."
                )
            if sensitive and self.auth.type != "none":
                raise ValueError(
                    "A credential provider cannot be combined with authentication headers."
                )
        return self


McpConnectionConfig = Annotated[
    StdioConnectionConfig | HttpConnectionConfig, Field(discriminator="transport")
]


class McpServer(Resource):
    name: NonemptyString
    description: str = ""
    connection: McpConnectionConfig
    source: ResourceSource
    enabled: StrictBool
    authorization_status: Literal["not_required", "required", "pending", "authorized", "failed"]
    diagnostics: list[Diagnostic] = Field(default_factory=list)


class McpServerCreate(StrictModel):
    name: NonemptyString
    description: str = ""
    connection: McpConnectionConfig
    write_scope: WriteScope
    enabled: StrictBool = False


class McpServerPatch(PatchModel):
    nullable_fields: ClassVar[frozenset[str]] = frozenset()
    name: NonemptyString | None = None
    description: str | None = None
    connection: McpConnectionConfig | None = None
    enabled: StrictBool | None = None


class McpFileEntry(StrictModel):
    id: NonemptyString | None = None
    description: str = ""
    enabled: StrictBool = False
    connection: McpConnectionConfig


McpServerPage = Page[McpServer]
