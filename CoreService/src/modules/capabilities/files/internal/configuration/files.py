"""Bounded YAML configuration reading without executing constructors or following links."""

import asyncio
import hashlib
import json
from collections import OrderedDict
from pathlib import Path
from threading import Lock
from typing import Any, Literal, Self

import yaml
from pydantic import Field, JsonValue, ValidationError, model_validator
from yaml.events import AliasEvent
from yaml.nodes import MappingNode, Node

from zeekagent.domain.context_compression import read_context_settings
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.models import StrictModel
from zeekagent.domain.providers import ProviderFileEntry
from zeekagent.domain.serialization import content_digest

# Reuse only the YAML-to-JSON conversion. Every reader still opens its own scoped file and
# validates a fresh model; a mutable provider or settings object is never shared with a caller.
_CACHE_ENTRIES = 8
_CACHE_ENTRY_BYTES = 256 * 1024
_documents: OrderedDict[Path, tuple[bytes, str]] = OrderedDict()
_cache_lock = Lock()


class UniqueSafeLoader(yaml.SafeLoader):
    def compose_node(self, parent: Any, index: Any) -> Node | None:
        if self.check_event(AliasEvent):
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                "YAML aliases are not supported in managed configuration.",
                422,
            )
        return super().compose_node(parent, index)

    def construct_mapping(self, node: MappingNode, deep: bool = False) -> dict[Any, Any]:
        self.flatten_mapping(node)
        result = {}
        for key_node, value_node in node.value:
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str) or key in result:
                raise ValueError("Configuration keys must be unique strings.")
            result[key] = self.construct_object(value_node, deep=deep)
        return result


class ConfigurationDocument(StrictModel):
    schema_version: Literal["1.0"] = "1.0"
    settings: dict[str, JsonValue] = Field(default_factory=dict)
    providers: dict[str, ProviderFileEntry] = Field(default_factory=dict)

    @model_validator(mode="after")
    def provider_keys_match_names(self) -> Self:
        if isinstance(self.settings.get("context"), dict):
            original = self.settings["context"]
            assert isinstance(original, dict)
            policy = read_context_settings(original)
            self.settings["context"] = policy.model_dump(mode="json", exclude_unset=True)
        for name, entry in self.providers.items():
            if name != entry.definition.name:
                raise ValueError("Each provider key must match its definition name.")
        ids = [entry.id for entry in self.providers.values() if entry.id is not None]
        if len(ids) != len(set(ids)):
            raise ValueError("Provider resource IDs must be unique within one source.")
        return self


def configuration_path(root: Path, *, workspace: bool) -> Path:
    base = root / ".zeek" if workspace else root
    path = base / "config.yaml"
    if base.is_symlink() or base.is_junction() or path.is_symlink() or path.is_junction():
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "Managed configuration paths cannot traverse links.", 403
        )
    if not path.resolve().is_relative_to(root.resolve()):
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED,
            "The configuration path is outside its declared scope.",
            403,
        )
    return path


def invalid_document(path: Path) -> ServiceError:
    return ServiceError(
        ErrorCode.INVALID_REQUEST,
        "The configuration file is invalid or cannot be read.",
        422,
        details={"path": str(path)},
    )


def parse_document(raw: bytes, path: Path) -> ConfigurationDocument:
    try:
        digest = hashlib.sha256(raw).digest() if len(raw) <= _CACHE_ENTRY_BYTES else None
        if digest is not None:
            with _cache_lock:
                cached = _documents.get(path)
                if cached and cached[0] == digest:
                    _documents.move_to_end(path)
                else:
                    cached = None
            if cached is not None:
                return ConfigurationDocument.model_validate(json.loads(cached[1]))
        data = yaml.load(raw.decode("utf-8"), Loader=UniqueSafeLoader)
        if data is None:
            data = {}
        # Timestamps and non-finite values must not enter the JSON configuration model.
        normalized = json.dumps(data, allow_nan=False, separators=(",", ":"))
        document = ConfigurationDocument.model_validate(data)
        if digest is not None and len(normalized) <= _CACHE_ENTRY_BYTES:
            with _cache_lock:
                _documents[path] = (digest, normalized)
                _documents.move_to_end(path)
                if len(_documents) > _CACHE_ENTRIES:
                    _documents.popitem(last=False)
        return document
    except (
        UnicodeError,
        yaml.YAMLError,
        ValueError,
        TypeError,
        RecursionError,
        ValidationError,
    ):
        raise invalid_document(path) from None


def read_document(path: Path, max_bytes: int = 4 * 1024 * 1024) -> ConfigurationDocument:
    try:
        with path.open("rb") as stream:
            raw = stream.read(max_bytes + 1)
    except FileNotFoundError:
        return ConfigurationDocument()
    except OSError:
        raise invalid_document(path) from None
    if len(raw) > max_bytes:
        raise ServiceError(ErrorCode.PAYLOAD_TOO_LARGE, "The configuration is too large.", 413)
    return parse_document(raw, path)


async def load_document(root: Path, *, workspace: bool) -> ConfigurationDocument:
    def read() -> ConfigurationDocument:
        return read_document(configuration_path(root, workspace=workspace))

    return await asyncio.to_thread(read)


def document_digest(document: ConfigurationDocument) -> str:
    return content_digest(document.model_dump(mode="json"))
