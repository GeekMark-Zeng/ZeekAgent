"""Read-only credential access granted to provider and transport adapters."""

from dataclasses import dataclass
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


class CredentialResolver(Protocol):
    async def __call__(
        self,
        credential_id: str,
        *,
        kind: CredentialKind,
        workspace_id: str | None,
    ) -> str | dict[str, JsonValue]: ...


@dataclass(frozen=True, slots=True)
class CredentialReadView:
    _resolve: CredentialResolver

    async def resolve(
        self,
        credential_id: str,
        *,
        kind: CredentialKind,
        workspace_id: str | None,
    ) -> str | dict[str, JsonValue]:
        return await self._resolve(credential_id, kind=kind, workspace_id=workspace_id)
