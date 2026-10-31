"""Explicit, preview-bound provider scope migration contracts."""

from pydantic import Field, StrictBool

from zeekagent.domain.configuration import WriteScope
from zeekagent.domain.models import StrictModel
from zeekagent.domain.providers import Provider
from zeekagent.domain.resources import NonemptyString


class ProviderScopeTarget(StrictModel):
    write_scope: WriteScope


class ProviderScopeMigration(ProviderScopeTarget):
    preview_digest: NonemptyString
    copy_credentials: StrictBool = False


class ProviderScopePreview(StrictModel):
    provider_id: str
    source_scope: WriteScope
    target_scope: WriteScope
    digest: str
    credential_copies: list[str] = Field(default_factory=list)
    session_ids: list[str] = Field(default_factory=list)
    configuration_paths: list[str] = Field(default_factory=list)
    blockers: list[str] = Field(default_factory=list)


class ProviderScopeMigrationResult(StrictModel):
    provider: Provider
    previous_provider_id: str
    updated_session_ids: list[str] = Field(default_factory=list)
    copied_credential_ids: list[str] = Field(default_factory=list)
