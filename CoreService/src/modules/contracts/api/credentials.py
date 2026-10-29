"""Read-only credential access granted to provider and transport adapters."""

from typing import Protocol

from pydantic import JsonValue

from zeekagent.domain.credentials import CredentialKind


class CredentialReader(Protocol):
    """Resolve a secret after the host verifies its live scope and intended purpose."""

    async def resolve(
        self,
        credential_id: str,
        *,
        kind: CredentialKind,
        workspace_id: str | None,
    ) -> str | dict[str, JsonValue]: ...
