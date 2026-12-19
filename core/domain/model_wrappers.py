"""Explicit model delegation for guarded and routed providers."""

from typing import Annotated, Self

from pydantic import Field, JsonValue, model_validator

from zeekagent.domain.models import StrictModel
from zeekagent.domain.resources import NonemptyString


class KalibrOptions(StrictModel):
    goal: NonemptyString
    tenant_id: NonemptyString
    paths: dict[NonemptyString, NonemptyString] = Field(min_length=1, max_length=8)


class SpendGuardOptions(StrictModel):
    model_ref: NonemptyString
    tenant_id: NonemptyString
    socket_path: NonemptyString
    budget_id: NonemptyString
    window_instance_id: NonemptyString
    unit: dict[str, JsonValue]
    pricing: dict[str, JsonValue]
    claim_amount_atomic: Annotated[str, Field(pattern=r"^[1-9][0-9]{0,29}$")]

    @model_validator(mode="after")
    def local_socket(self) -> Self:
        if not self.socket_path.startswith("/") or "\x00" in self.socket_path:
            raise ValueError("SpendGuard requires an absolute local Unix socket path.")
        return self
