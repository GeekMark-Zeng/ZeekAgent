"""Canonical destination identities cannot introduce URL or ambiguous policy syntax."""

import pytest
from pydantic import ValidationError

from zeekagent.domain.container_network import NetworkTarget
from zeekagent.domain.mcp import StdioConnectionConfig
from zeekagent.domain.processes import NetworkShellInput


@pytest.mark.parametrize(
    "host,canonical", [("Example.COM.", "example.com"), ("2001:0db8::1", "2001:db8::1")]
)
def test_targets_are_normalized_before_review(host, canonical):
    assert NetworkTarget(host=host, port=443).host == canonical


@pytest.mark.parametrize(
    "host", ["https://example.com", "*.example.com", "example.com:443", "example.com\nHost: hidden"]
)
def test_targets_reject_urls_wildcards_and_header_syntax(host):
    with pytest.raises(ValidationError):
        NetworkTarget(host=host, port=443)


@pytest.mark.parametrize("schema", [NetworkShellInput, StdioConnectionConfig])
def test_conflicting_private_scopes_are_rejected_before_execution(schema):
    data = {
        "command": "echo",
        "network_targets": [
            {"host": "example.com", "port": 443},
            {"host": "EXAMPLE.COM", "port": 443, "allow_private": True},
        ],
    }
    if schema is StdioConnectionConfig:
        data["execution_mode"] = "isolated"
    with pytest.raises(ValidationError, match="conflicting"):
        schema.model_validate(data)
