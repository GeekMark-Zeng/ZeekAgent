"""Explicit MCP transports and credential references for managed server definitions."""

import re
from typing import Annotated, ClassVar, Literal, Self
from urllib.parse import parse_qs, urlsplit

from pydantic import Field, JsonValue, StrictBool, field_validator, model_validator

from zeekagent.domain.configuration import ResourceSource, WriteScope
from zeekagent.domain.container_network import NetworkTarget, validate_targets
from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.operations import Digest, ExecutionContext
from zeekagent.domain.resources import (
    NonemptyString,
    Page,
    PatchModel,
    Resource,
    _nonnullable_schema,
)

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
    client_id: str | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )
    authorization_url: str | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )
    token_url: str | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )
    pkce: StrictBool = Field(default=True, json_schema_extra={"const": True})

    @field_validator("client_id", "authorization_url", "token_url", mode="before")
    @classmethod
    def optional_strings_are_not_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit optional OAuth fields instead of setting them to null.")
        return value

    @model_validator(mode="after")
    def require_pkce(self) -> Self:
        if not self.pkce:
            raise ValueError("MCP OAuth requires PKCE.")
        for url in (self.authorization_url, self.token_url):
            if url is not None:
                http_endpoint(url)
                if set(parse_qs(urlsplit(url).query)) & {
                    "client_secret",
                    "access_token",
                    "refresh_token",
                    "code",
                    "code_verifier",
                }:
                    raise ValueError("OAuth secrets must not be embedded in endpoint URLs.")
        return self


McpAuth = Annotated[NoMcpAuth | BearerMcpAuth | OAuthMcpAuth, Field(discriminator="type")]


class StdioConnectionConfig(StrictModel):
    transport: Literal["stdio"] = "stdio"
    command: NonemptyString
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] = Field(default_factory=dict)
    cwd: str | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )
    execution_mode: Literal["trusted_local", "isolated"]
    trusted_host: StrictBool = False
    workspace_access: Literal["workspace_readonly", "workspace_full"] = Field(
        default="workspace_readonly", exclude_if=lambda value: value == "workspace_readonly"
    )
    network_targets: Annotated[list[NetworkTarget], Field(max_length=64)] = Field(
        default_factory=list, exclude_if=lambda value: not value
    )
    _network_targets = field_validator("network_targets")(validate_targets)

    @field_validator("cwd", mode="before")
    @classmethod
    def cwd_is_not_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit cwd instead of setting it to null.")
        return value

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
        if self.network_targets and self.execution_mode != "isolated":
            raise ValueError("Network target enforcement requires an isolated MCP server.")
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


class McpConnection(Resource):
    server_id: NonemptyString
    session_id: NonemptyString
    execution_context: ExecutionContext
    status: Literal["disconnected", "connecting", "ready", "idle", "failed", "closing"] = (
        "disconnected"
    )
    protocol_version: str | None = None
    last_error: Diagnostic | None = None
    job_id: str | None = None


class McpConnectionCreate(StrictModel):
    session_id: NonemptyString
    execution_context: ExecutionContext


class McpTool(Resource):
    server_id: NonemptyString
    name: str
    qualified_name: str
    description: str = ""
    input_schema: dict[str, JsonValue]
    output_schema: dict[str, JsonValue] | None = None
    enabled: StrictBool = False
    catalog_digest: Digest
    catalog_approved: StrictBool = False
    annotations: dict[str, JsonValue] = Field(default_factory=dict)


class McpToolBinding(StrictModel):
    tool: McpTool
    server: McpServer


class McpToolPatch(StrictModel):
    enabled: StrictBool
    catalog_digest: Digest | None = Field(
        default=None, exclude_if=lambda value: value is None, json_schema_extra=_nonnullable_schema
    )

    @field_validator("catalog_digest", mode="before")
    @classmethod
    def digest_is_not_null(cls, value: object) -> object:
        if value is None:
            raise ValueError("Omit catalog_digest instead of setting it to null.")
        return value


McpConnectionPage = Page[McpConnection]
McpToolPage = Page[McpTool]
