"""Read and render bounded mcpServers documents without executing configured targets."""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from zeekagent.configuration.atomic_file import MAX_CONFIG_BYTES, bytes_digest, read_bytes
from zeekagent.configuration.resource_files import resource_path
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.mcp import McpFileEntry
from zeekagent.domain.models import Diagnostic


@dataclass(frozen=True)
class McpDocument:
    entries: dict[str, McpFileEntry]
    digest: str
    diagnostics: list[Diagnostic]


def unique_object(items: list[tuple[str, Any]]) -> dict[str, Any]:
    result = {}
    for name, value in items:
        if name in result:
            raise ValueError("Duplicate MCP configuration key.")
        result[name] = value
    return result


def parse_mcp(data: bytes | None) -> McpDocument:
    if data is None:
        return McpDocument({}, bytes_digest(None), [])
    if len(data) > MAX_CONFIG_BYTES:
        raise ServiceError(
            ErrorCode.PAYLOAD_TOO_LARGE, "The MCP configuration exceeds its byte limit.", 413
        )
    diagnostics = []
    try:
        value = json.loads(data.decode("utf-8-sig"), object_pairs_hook=unique_object)
        json.dumps(value, allow_nan=False)
        if not isinstance(value, dict) or set(value) - {"mcpServers", "schema_version"}:
            raise ValueError("Invalid MCP document.")
        if value.get("schema_version", "1.0") != "1.0" or not isinstance(
            value.get("mcpServers"), dict
        ):
            raise ValueError("Invalid MCP document version or server map.")
        entries = {}
        for name, raw in value["mcpServers"].items():
            if not name.strip() or not isinstance(raw, dict):
                raise ValueError("Invalid MCP server entry.")
            entry = dict(raw)
            metadata = {
                key: entry.pop(key) for key in ("id", "enabled", "description") if key in entry
            }
            if "connection" in entry:
                if set(entry) != {"connection"}:
                    raise ValueError("Nested and flattened MCP transports cannot be combined.")
                connection = dict(entry["connection"])
            else:
                connection = entry
            legacy_type = connection.pop("type", None)
            transport = connection.get("transport", legacy_type)
            if transport is None:
                if ("command" in connection) == ("url" in connection):
                    raise ValueError("An inferred MCP transport must be unambiguous.")
                transport = "stdio" if "command" in connection else "streamable_http"
            if transport == "streamable-http":
                transport = "streamable_http"
            if (
                legacy_type is not None
                and "transport" in connection
                and legacy_type.replace("-", "_") != transport
            ):
                raise ValueError("MCP transport aliases disagree.")
            connection["transport"] = transport
            if transport == "stdio" and "execution_mode" not in connection:
                connection["execution_mode"] = "trusted_local"
                diagnostics.append(
                    Diagnostic(
                        code="legacy_mcp_execution_mode",
                        severity="warning",
                        message="A legacy stdio definition requires explicit trusted-local "
                        "authorization before launch.",
                        path=name,
                    )
                )
            elif transport in {"streamable_http", "sse"}:
                connection.setdefault("auth", {"type": "none"})
            entries[name] = McpFileEntry.model_validate({**metadata, "connection": connection})
        identifiers = [entry.id for entry in entries.values() if entry.id is not None]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("MCP IDs must be unique within a source.")
        return McpDocument(entries, bytes_digest(data), diagnostics)
    except (ValueError, TypeError, AttributeError, RecursionError, UnicodeError, ValidationError):
        raise ServiceError(
            ErrorCode.INVALID_REQUEST,
            "The MCP configuration is invalid; check transports, references, and duplicate keys.",
            422,
        ) from None


def read_mcp(root: Path, relative: str = "mcp.json") -> McpDocument:
    path = resource_path(root, relative)
    if path.exists() and path.stat().st_nlink != 1:
        raise ServiceError(
            ErrorCode.PERMISSION_DENIED, "MCP configuration cannot share an inode.", 403
        )
    return parse_mcp(read_bytes(path))


def render_mcp(entries: dict[str, McpFileEntry]) -> bytes:
    servers = {}
    for name, entry in entries.items():
        value = entry.model_dump(mode="json", exclude_none=True)
        connection = value.pop("connection")
        servers[name] = {**value, **connection}
    return (
        json.dumps(
            {"schema_version": "1.0", "mcpServers": servers},
            ensure_ascii=False,
            indent=2,
            allow_nan=False,
        )
        + "\n"
    ).encode("utf-8")
