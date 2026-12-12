"""Immutable container scope available before any MCP transport is loaded."""

from dataclasses import dataclass
from pathlib import Path

from zeekagent.domain.container_network import NetworkTarget
from zeekagent.domain.sandbox import SandboxSettings


@dataclass(frozen=True)
class ContainerMcpSpec:
    settings: SandboxSettings
    root: Path
    cwd: Path
    data_dir: Path
    operation_id: str
    environment_id: str
    read_only: bool = True
    network_targets: tuple[NetworkTarget, ...] = ()
