"""Exact destinations and bounded transfer settings for isolated command egress."""

import ipaddress
import re
from typing import Annotated

from pydantic import Field, field_validator

from zeekagent.domain.models import PositiveInt, StrictModel


class NetworkTarget(StrictModel):
    host: Annotated[str, Field(min_length=1, max_length=253)]
    port: Annotated[int, Field(strict=True, ge=1, le=65535)]
    allow_private: bool = False

    @field_validator("host")
    @classmethod
    def canonical_host(cls, value: str) -> str:
        try:
            return ipaddress.ip_address(value).compressed
        except ValueError:
            host = value.rstrip(".").encode("idna").decode("ascii").lower()
            if (
                not host
                or len(host) > 253
                or any(
                    not re.fullmatch(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?", label)
                    for label in host.split(".")
                )
            ):
                raise ValueError("Use an exact DNS hostname or IP address.") from None
            return host


class EgressLimits(StrictModel):
    max_connections: Annotated[int, Field(strict=True, ge=1, le=64)] = 10
    max_transfer_bytes: PositiveInt = 64 * 1024 * 1024
    idle_timeout_seconds: Annotated[float, Field(gt=0, le=3600)] = 30


def validate_targets(values: list[NetworkTarget]) -> list[NetworkTarget]:
    scopes: dict[tuple[str, int], bool] = {}
    for target in values:
        identity = target.host, target.port
        if identity in scopes and scopes[identity] != target.allow_private:
            raise ValueError("A destination cannot declare conflicting private-network access.")
        scopes[identity] = target.allow_private
    return values
