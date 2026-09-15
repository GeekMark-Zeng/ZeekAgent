"""Explicit OCI inference dialect and authentication selection."""

from typing import Literal, Self

from pydantic import Field, model_validator

from zeekagent.domain.models import StrictModel
from zeekagent.domain.resources import NonemptyString


class OCIOptions(StrictModel):
    compartment_id: NonemptyString
    dialect: Literal["generic", "cohere", "google", "openai", "meta"] = "generic"
    auth_mode: Literal["api_key", "security_token", "profile"] = "api_key"
    config_file: NonemptyString | None = Field(default=None, exclude_if=lambda value: value is None)
    profile: NonemptyString = "DEFAULT"

    @model_validator(mode="after")
    def explicit_profile(self) -> Self:
        if (self.auth_mode == "profile") != (self.config_file is not None):
            raise ValueError("OCI profile authentication requires an explicit config file only.")
        return self
