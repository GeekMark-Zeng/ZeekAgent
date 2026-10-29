"""Trusted permission facts and decisions; these values do not grant execution authority."""

from dataclasses import dataclass
from pathlib import Path
from typing import Literal

PermissionLevel = Literal["workspace_readonly", "workspace_full", "full"]


EffectKind = Literal[
    "file_read",
    "file_write",
    "file_delete",
    "network",
    "shell",
    "git",
    "mcp",
    "configuration",
    "system",
]


@dataclass(frozen=True)
class HardLimit:
    source: str
    permission: PermissionLevel = "full"
    allowed_tools: frozenset[str] | None = None


@dataclass(frozen=True)
class ActionFacts:
    """Produced by a trusted tool adapter, never deserialized from an LLM tool call."""

    tool: str
    kind: EffectKind
    paths: tuple[Path, ...] = ()
    read_only: bool = False
    high_risk: bool = False
    target_authorized: bool = False
    explicit_instruction: bool = False


@dataclass(frozen=True)
class PermissionDecision:
    disposition: Literal["allow", "deny", "ask"]
    reason: str
    high_risk: bool = False
    reusable: bool = False
    resolved_paths: tuple[Path, ...] = ()
