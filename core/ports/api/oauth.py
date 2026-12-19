"""Native MCP token storage extended only with pending discovery metadata."""

from typing import Protocol

from mcp.client.auth import TokenStorage
from mcp.shared.auth import OAuthMetadata


class OAuthSession(TokenStorage, Protocol):
    pending_metadata: OAuthMetadata | None
