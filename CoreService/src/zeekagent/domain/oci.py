"""Explicit OCI inference dialect and authentication selection."""

from pathlib import Path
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
        if self.config_file is not None and not (
            Path(self.config_file).is_absolute() or self.config_file.startswith(("~/", "~\\"))
        ):
            raise ValueError("OCI config paths must be absolute or relative to the user's home.")
        return self
