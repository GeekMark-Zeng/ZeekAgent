"""Construct native OAuth flows with stored expiry represented in the public context."""

from collections.abc import Awaitable, Callable

from mcp.client.auth import OAuthClientProvider
from mcp.shared.auth import AuthorizationCodeResult, OAuthClientMetadata, OAuthMetadata

from zeekagent.integrations.oauth_storage import NativeOAuthStorage


async def native_oauth_provider(
    url: str,
    metadata: OAuthClientMetadata,
    storage: NativeOAuthStorage,
    *,
    redirect: Callable[[str], Awaitable[None]] | None = None,
    callback: Callable[[], Awaitable[AuthorizationCodeResult]] | None = None,
    server_metadata: OAuthMetadata | None = None,
) -> OAuthClientProvider:
    provider = OAuthClientProvider(
        url,
        metadata,
        storage,
        redirect_handler=redirect,
        callback_handler=callback,
    )
    tokens = await storage.get_tokens()
    if tokens is not None:
        # The SDK loads tokens during its first flow but does not reconstruct expiry.
        # Seed the public context with the remaining lifetime before it checks validity.
        provider.context.update_token_expiry(tokens)
    if server_metadata is not None:
        provider.context.oauth_metadata = server_metadata
        provider.context.auth_server_url = str(server_metadata.issuer)
    return provider
