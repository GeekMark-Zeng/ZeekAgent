"""Reserved V1 developer registration API; runtime activation is deliberately separate."""

import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points
from typing import Literal, Protocol

from pydantic import Field, JsonValue

from zeekagent.domain.models import StrictModel

ENTRY_POINT_GROUP = "zeekagent.extensions.v1"
API_VERSION: Literal[1] = 1
ExtensionKind = Literal["tool", "agent_mode", "command", "workflow_node"]
_NAME = re.compile(r"[a-z][a-z0-9_-]{0,63}\Z")


class Contribution(StrictModel):
    kind: ExtensionKind
    name: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    description: str = Field(min_length=1, max_length=4096)
    input_schema: dict[str, JsonValue] = Field(default_factory=dict)
    output_schema: dict[str, JsonValue] = Field(default_factory=dict)


class ExtensionManifest(StrictModel):
    api_version: Literal[1] = API_VERSION
    namespace: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,63}$")
    contributions: list[Contribution] = Field(max_length=1000)


@dataclass(frozen=True)
class ExtensionEntry:
    name: str
    target: str
    distribution: str | None
    version: str | None


class Registrar(Protocol):
    def register(self, manifest: ExtensionManifest) -> tuple[str, ...]: ...


class ExtensionProvider(Protocol):
    """Entry points may target this callable once a host supports explicit activation."""

    def __call__(self, registrar: Registrar) -> None: ...


def discover(
    source: Callable[[], Iterable[EntryPoint]] | None = None,
) -> tuple[ExtensionEntry, ...]:
    """Read installed distribution metadata without importing or loading entry point targets."""
    entries = source() if source is not None else entry_points(group=ENTRY_POINT_GROUP)
    result = []
    for entry in entries:
        if entry.group != ENTRY_POINT_GROUP:
            continue
        if not _NAME.fullmatch(entry.name):
            raise ValueError("An extension entry point has an invalid namespace.")
        result.append(
            ExtensionEntry(
                name=entry.name,
                target=entry.value,
                distribution=entry.dist.name if entry.dist else None,
                version=entry.dist.version if entry.dist else None,
            )
        )
    return tuple(sorted(result, key=lambda item: (item.name, item.distribution or "", item.target)))


class ExtensionRegistry:
    """Register declarative contributions atomically, without executing implementations.

    V1 reserves this API for host integration. Registering a descriptor does not add a
    tool, HTTP command, Agent mode, or executable workflow node to the service runtime.
    """

    def __init__(self) -> None:
        self._manifests: dict[str, ExtensionManifest] = {}
        self._contributions: dict[str, Contribution] = {}

    def register(self, manifest: ExtensionManifest) -> tuple[str, ...]:
        frozen = ExtensionManifest.model_validate(manifest.model_dump(mode="json"))
        if frozen.namespace in self._manifests:
            raise ValueError("The extension namespace is already registered.")
        staged: dict[str, Contribution] = {}
        for item in frozen.contributions:
            key = f"extension:{frozen.namespace}/{item.kind}/{item.name}"
            if key in staged:
                raise ValueError("An extension contribution is declared more than once.")
            staged[key] = item
        self._manifests[frozen.namespace] = frozen
        self._contributions.update(staged)
        return tuple(staged)

    def get(self, qualified_name: str) -> Contribution:
        return self._contributions[qualified_name].model_copy(deep=True)

    def list(self, kind: ExtensionKind | None = None) -> dict[str, Contribution]:
        return {
            key: value.model_copy(deep=True)
            for key, value in sorted(self._contributions.items())
            if kind is None or value.kind == kind
        }
