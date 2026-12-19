"""MCP configuration parsing stays declarative and preserves credential references."""

import json

import pytest
from pydantic import ValidationError

from tests.api.contracts import assert_design_schema
from zeekagent.adapters.engines.runtime.execution.internal.configuration.mcp_files import (
    parse_mcp,
    read_mcp,
    render_mcp,
)
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.mcp import McpServerCreate


def document(connection):
    return json.dumps({"mcpServers": {"example": connection}}).encode()


@pytest.mark.parametrize(
    "connection,expected",
    [
        (
            {
                "transport": "stdio",
                "execution_mode": "trusted_local",
                "command": "python",
                "args": ["server.py"],
                "env": {"TOKEN": "$SERVICE_TOKEN"},
            },
            "stdio",
        ),
        ({"transport": "streamable_http", "url": "https://example.com/mcp/"}, "streamable_http"),
        (
            {
                "transport": "sse",
                "url": "https://example.com/events",
                "headers": {"Authorization": "Bearer ${TOKEN}"},
            },
            "sse",
        ),
    ],
)
def test_canonical_transport_is_explicit_and_round_trips_without_enabling(connection, expected):
    parsed = parse_mcp(document(connection))
    entry = parsed.entries["example"]
    assert entry.connection.transport == expected and not entry.enabled
    assert_design_schema("McpConnectionConfig", entry.connection.model_dump(mode="json"))
    assert parse_mcp(render_mcp(parsed.entries)).entries == parsed.entries
    if expected == "stdio":
        assert entry.connection.execution_mode == "trusted_local"
        assert entry.connection.env["TOKEN"] == "$SERVICE_TOKEN"
        assert parsed.diagnostics == []
    elif expected == "streamable_http":
        assert entry.connection.url.endswith("/mcp/")


@pytest.mark.parametrize(
    "connection",
    [
        {"command": "python", "url": "https://example.com"},
        {"type": "stdio", "transport": "sse", "url": "https://example.com"},
        {"command": "python", "env": {"TOKEN": "persisted-secret"}},
        {"transport": "streamable_http", "url": "server.py"},
        {"url": "https://user:password@example.com/mcp"},
        {"url": "https://example.com/mcp", "id": ""},
        {"command": "python", "cwd": None},
        {"url": "https://example.com/mcp", "auth": {"type": "oauth2", "client_id": None}},
        {
            "url": "https://example.com/mcp",
            "headers": {"Authorization": "Bearer persisted-secret${TOKEN}"},
        },
        {"url": "https://example.com/mcp", "headers": {"Authorization": "Bearer persisted-secret"}},
        {
            "url": "https://example.com/mcp",
            "headers": {"Accept": "text/plain\r\nAuthorization: secret"},
        },
        {"url": "https://example.com/mcp", "auth": {"type": "oauth2", "pkce": False}},
        {
            "url": "https://example.com/mcp",
            "auth": {"type": "bearer", "credential_ref": "key"},
            "headers": {"Authorization": "$TOKEN"},
        },
    ],
)
def test_ambiguous_transports_inline_credentials_and_invalid_auth_are_rejected(connection):
    with pytest.raises(ServiceError) as rejected:
        parse_mcp(document(connection))
    assert rejected.value.status_code == 422
    assert "persisted-secret" not in rejected.value.message


@pytest.mark.parametrize(
    "raw",
    [
        b'{"mcpServers":{"same":{},"same":{}}}',
        b'{"mcpServers":{},"mcpServers":{}}',
        b'{"mcpServers":{},"unknown":NaN}',
        b'{"mcpServers":[],"schema_version":"1.0"}',
    ],
)
def test_duplicate_and_non_json_documents_are_rejected(raw):
    with pytest.raises(ServiceError) as rejected:
        parse_mcp(raw)
    assert rejected.value.status_code == 422


def test_reading_missing_mcp_file_returns_empty_configuration_without_writing(tmp_path):
    assert read_mcp(tmp_path).entries == {}
    assert list(tmp_path.iterdir()) == []


def test_public_create_requires_explicit_execution_mode_and_defaults_to_disabled():
    value = {
        "name": "example",
        "connection": {"transport": "stdio", "command": "python"},
        "write_scope": {"scope": "user"},
    }
    with pytest.raises(ValidationError):
        McpServerCreate.model_validate(value)
    value["connection"]["execution_mode"] = "isolated"
    parsed = McpServerCreate.model_validate(value)
    assert not parsed.enabled and not parsed.connection.trusted_host
    assert_design_schema("McpServerCreate", parsed.model_dump(mode="json"))
