"""External OAuth transactions and single-use callback results."""

from datetime import datetime
from typing import Literal

from pydantic import Field

from zeekagent.domain.models import Diagnostic, StrictModel
from zeekagent.domain.resources import NonemptyString, Resource


class OAuthSettings(StrictModel):
    authorization_ttl_seconds: int = Field(default=600, ge=1, le=86400)
    pending_authorizations: int = Field(default=20, ge=1, le=1000)


class AuthorizationCreate(StrictModel):
    scopes: list[str] = Field(default_factory=list, max_length=100)
    session_id: NonemptyString | None = None


class Authorization(Resource):
    server_id: NonemptyString
    status: Literal["pending", "authorized", "denied", "failed", "expired"] = "pending"
    authorization_url: str | None = None
    expires_at: datetime
    credential_ref: str | None = None
    diagnostics: list[Diagnostic] = Field(default_factory=list)
    callback_url: str


class OAuthCallbackResult(StrictModel):
    authorization_id: str
    status: Literal["authorized", "denied", "failed"]
    message: str
