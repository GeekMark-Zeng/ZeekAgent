"""Validated startup configuration and local transport boundaries."""

import ipaddress
import json
import os
from pathlib import Path
from urllib.parse import urlsplit

from pydantic import Field, field_validator

from zeekagent.domain.authorizations import OAuthSettings
from zeekagent.domain.context_compression import ContextSettings
from zeekagent.domain.exports import ExportSettings
from zeekagent.domain.forks import ForkSettings
from zeekagent.domain.harness import HarnessFeature
from zeekagent.domain.installations import InstallationSettings
from zeekagent.domain.models import Limits, MemorySettings, SearchSettings, StrictModel
from zeekagent.domain.pipeline import PipelineSettings
from zeekagent.domain.processes import ProcessSettings
from zeekagent.domain.sandbox import SandboxSettings
from zeekagent.domain.web_tools import WebSettings
from zeekagent.domain.working_copies import WorkingCopySettings


def is_loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    if "%" in host:
        return False
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def validate_origin(value: str) -> str:
    try:
        origin = urlsplit(value)
        port = origin.port
    except ValueError as exc:
        raise ValueError("An origin must be an exact local HTTP or HTTPS origin.") from exc
    if (
        origin.scheme not in {"http", "https"}
        or not origin.hostname
        or not is_loopback_host(origin.hostname)
        or origin.username is not None
        or origin.password is not None
        or origin.path
        or origin.query
        or origin.fragment
        or (port is not None and not 1 <= port <= 65535)
        or any(character.isspace() for character in value)
    ):
        raise ValueError("An origin must be an exact local HTTP or HTTPS origin.")
    return value


class EventSettings(StrictModel):
    batch_size: int = Field(default=128, ge=1, le=1000)
    heartbeat_seconds: float = Field(default=15, gt=0, le=600)
    send_timeout_seconds: float = Field(default=15, gt=0, le=600)
    retention_check_seconds: float = Field(default=60, ge=1, le=3600)


class AppSettings(StrictModel):
    harness_disabled: tuple[HarnessFeature, ...] = ()
    data_dir: Path = Field(default_factory=lambda: Path.home() / ".zeek")
    user_home: Path = Field(
        default_factory=lambda: Path(os.environ.get("ZEEK_USER_HOME", Path.home()))
    )
    host: str = "127.0.0.1"
    port: int = Field(default=8765, ge=1, le=65535)
    allowed_origins: list[str] = Field(default_factory=list)
    default_model_ref: str | None = Field(default=None, min_length=1)
    max_request_bytes: int = Field(default=16 * 1024 * 1024, ge=1)
    max_document_depth: int = Field(default=64, ge=1)
    max_document_items: int = Field(default=100000, ge=1)
    sqlite_busy_timeout_ms: int = Field(default=5000, ge=1)
    limits: Limits = Field(default_factory=Limits)
    search: SearchSettings = Field(default_factory=SearchSettings)
    memory: MemorySettings = Field(default_factory=MemorySettings)
    events: EventSettings = Field(default_factory=EventSettings)
    exports: ExportSettings = Field(default_factory=ExportSettings)
    working_copies: WorkingCopySettings = Field(default_factory=WorkingCopySettings)
    processes: ProcessSettings = Field(default_factory=ProcessSettings)
    web: WebSettings = Field(default_factory=WebSettings)
    sandbox: SandboxSettings = Field(default_factory=SandboxSettings)
    pipeline: PipelineSettings = Field(default_factory=PipelineSettings)
    forks: ForkSettings = Field(default_factory=ForkSettings)
    context: ContextSettings = Field(default_factory=ContextSettings)
    oauth: OAuthSettings = Field(default_factory=OAuthSettings)
    installations: InstallationSettings = Field(default_factory=InstallationSettings)

    @field_validator("host")
    @classmethod
    def local_binding_only(cls, value: str) -> str:
        if not is_loopback_host(value):
            raise ValueError("The service can only bind to a loopback address.")
        return "127.0.0.1" if value.lower() == "localhost" else value

    @field_validator("data_dir", "user_home")
    @classmethod
    def absolute_data_directory(cls, value: Path) -> Path:
        return value.expanduser().resolve()

    @field_validator("allowed_origins")
    @classmethod
    def local_origins_only(cls, values: list[str]) -> list[str]:
        return list(dict.fromkeys(validate_origin(value) for value in values))

    @classmethod
    def from_environment(cls) -> "AppSettings":
        values: dict[str, object] = {}
        for field, variable in (
            ("data_dir", "ZEEK_DATA_DIR"),
            ("user_home", "ZEEK_USER_HOME"),
            ("host", "ZEEK_HOST"),
            ("port", "ZEEK_PORT"),
            ("default_model_ref", "ZEEK_DEFAULT_MODEL"),
            ("max_document_depth", "ZEEK_MAX_DOCUMENT_DEPTH"),
            ("max_document_items", "ZEEK_MAX_DOCUMENT_ITEMS"),
        ):
            if variable in os.environ:
                values[field] = os.environ[variable]
        if "ZEEK_ALLOWED_ORIGINS" in os.environ:
            values["allowed_origins"] = json.loads(os.environ["ZEEK_ALLOWED_ORIGINS"])
        if "ZEEK_HARNESS_DISABLED" in os.environ:
            values["harness_disabled"] = tuple(
                name.strip()
                for name in os.environ["ZEEK_HARNESS_DISABLED"].split(",")
                if name.strip()
            )
        return cls.model_validate(values)
