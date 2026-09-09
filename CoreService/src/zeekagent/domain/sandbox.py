"""Local Linux container execution settings with explicit immutable image selection."""

import os
import sys
from typing import Annotated, Self

from pydantic import Field, model_validator

from zeekagent.domain.container_network import EgressLimits
from zeekagent.domain.models import PositiveInt, StrictModel


def default_user() -> int:
    if sys.platform != "win32":
        return os.getuid() or 1000
    return 1000


class SandboxSettings(StrictModel):
    enabled: bool = False
    image: Annotated[str, Field(pattern=r"^sha256:[a-f0-9]{64}$")] | None = None
    endpoint: str | None = None
    uid: PositiveInt = Field(default_factory=default_user)
    gid: PositiveInt = Field(default_factory=default_user)
    memory_bytes: Annotated[int, Field(strict=True, ge=64 * 1024 * 1024)] = 512 * 1024 * 1024
    cpus: Annotated[float, Field(gt=0, le=64)] = 1
    pids_limit: Annotated[int, Field(strict=True, ge=16, le=4096)] = 128
    tmpfs_bytes: Annotated[int, Field(strict=True, ge=1024 * 1024)] = 64 * 1024 * 1024
    heartbeat_seconds: Annotated[float, Field(ge=1, le=10)] = 2
    lease_seconds: Annotated[float, Field(ge=5, le=60)] = 15
    network_limits: EgressLimits = Field(
        default_factory=EgressLimits, exclude_if=lambda value: value == EgressLimits()
    )

    @model_validator(mode="after")
    def local_engine_and_valid_lease(self) -> Self:
        if self.endpoint is not None and not (
            self.endpoint.startswith("unix:///")
            or self.endpoint == "npipe:////./pipe/docker_engine"
        ):
            raise ValueError(
                "Only an explicitly local Unix socket or Docker engine named pipe is supported."
            )
        if self.endpoint is not None and any(c in self.endpoint for c in "\x00\r\n"):
            raise ValueError("The engine endpoint contains invalid characters.")
        if self.lease_seconds < self.heartbeat_seconds * 3 + 5:
            raise ValueError(
                "The lease must allow three heartbeat intervals and engine request timeout."
            )
        return self
