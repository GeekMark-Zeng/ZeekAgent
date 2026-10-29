"""Capability adapters receive scoped credential resolution, not credential administration."""

from zeekagent.modules.contracts.api.credentials import CredentialReadView


async def test_credential_read_view_preserves_purpose_and_scope_without_exposing_writes():
    calls = []

    async def resolve(identifier, *, kind, workspace_id):
        calls.append((identifier, kind, workspace_id))
        return "fixture-secret"

    reader = CredentialReadView(resolve)
    assert (
        await reader.resolve("key", kind="provider_api_key", workspace_id="workspace-a")
        == "fixture-secret"
    )
    assert calls == [("key", "provider_api_key", "workspace-a")]
    for name in ("create", "replace_secret", "revoke", "database", "vault"):
        assert not hasattr(reader, name)
