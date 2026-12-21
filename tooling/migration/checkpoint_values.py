"""Decode known current-26 serializer values without invoking any Python constructors."""

import base64
import json
import math
import sqlite3
from dataclasses import dataclass
from typing import Any

import ormsgpack

from zeekagent.adapters.storage.internal.persistence.checkpoint_codec import (
    CHUNK_SIZE,
    STORAGE_TYPE,
    decode_payload,
    payload_digest,
)
from zeekagent.adapters.storage.internal.persistence.checkpoint_payloads import CHUNKS_SELECT

MAX_PAYLOAD = 64 * 1024 * 1024
TAG = "$zeek.legacy"
_ALLOWED = {
    (1, "langgraph.types", "Send"),
    (2, "langgraph.types", "Interrupt"),
    (2, "langgraph.types", "Overwrite"),
    (5, "langchain_core.messages.ai", "AIMessage"),
    (5, "langchain_core.messages.human", "HumanMessage"),
    (5, "langchain_core.messages.modifier", "RemoveMessage"),
    (5, "langchain_core.messages.system", "SystemMessage"),
    (5, "langchain_core.messages.tool", "ToolMessage"),
}


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate JSON field in the source")
    return result


def read_json(raw: bytes | str) -> Any:
    return json.loads(raw, object_pairs_hook=_unique)


@dataclass(frozen=True)
class _Typed:
    name: str
    data: Any


def _exact(raw: bytes) -> Any:
    # The pinned serializer writes canonical MessagePack, preserving dictionary order.
    # Its reader silently folds duplicate keys and ignores following objects. Verify the
    # exact bytes with extensions still opaque before interpreting any nested payload.
    data = ormsgpack.unpackb(raw, ext_hook=ormsgpack.Ext)
    if ormsgpack.packb(data) != raw:
        raise ValueError("Noncanonical or incomplete checkpoint serialization")
    return data


def _unpack(raw: bytes, level: int = 0) -> Any:
    if level > 32:
        raise ValueError("Nested serializer extension limit exceeded")
    _exact(raw)

    def extension(code: int, blob: bytes) -> _Typed:
        fields = _unpack(blob, level + 1)
        if (
            not isinstance(fields, list)
            or len(fields) not in (3, 4)
            or not isinstance(fields[0], str)
            or not isinstance(fields[1], str)
            or (code, fields[0], fields[1]) not in _ALLOWED
        ):
            raise ValueError("Unsupported checkpoint extension")
        if fields[3:] != (["model_validate_json"] if code == 5 else []):
            raise ValueError("Unexpected checkpoint extension method")
        if not isinstance(fields[2], list if code == 1 else dict):
            raise ValueError("Malformed checkpoint extension data")
        return _Typed(fields[1], fields[2])

    return ormsgpack.unpackb(raw, ext_hook=extension)


def _normalize(value: Any, depth: int = 0) -> Any:
    if depth > 96:
        raise ValueError("Checkpoint storage nesting limit exceeded")
    if isinstance(value, _Typed):
        return {TAG: value.name, "data": _normalize(value.data, depth + 1)}
    if isinstance(value, bytes):
        return {TAG: "Bytes", "data": base64.b64encode(value).decode("ascii")}
    if isinstance(value, dict):
        if TAG in value:
            raise ValueError("Reserved checkpoint marker in untyped input")
        return {key: _normalize(child, depth + 1) for key, child in value.items()}
    if isinstance(value, list):
        return [_normalize(child, depth + 1) for child in value]
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("Cannot migrate non-finite floating point values")
    return value


def _hydrate(db: sqlite3.Connection, digest: bytes) -> tuple[str, bytes]:
    manifest_row = db.execute(
        "SELECT manifest FROM zeek_checkpoint_payloads WHERE digest=?", (digest,)
    ).fetchone()
    if manifest_row is None:
        raise ValueError("Missing compact checkpoint manifest")
    manifest = manifest_row[0]
    kind, length, pieces = _exact(manifest)
    if (
        not isinstance(kind, str)
        or type(length) is not int
        or not 0 <= length <= MAX_PAYLOAD
        or not isinstance(pieces, list)
        or any(type(piece) is not bytes or len(piece) != 32 for piece in pieces)
    ):
        raise ValueError("Malformed or oversized compact checkpoint manifest")
    expected = set(pieces)
    chunks = []
    accumulated = 0
    for chunk, size, codec, content in db.execute(CHUNKS_SELECT, (digest,)):
        if chunk not in expected or not 0 < size <= CHUNK_SIZE or len(content) > CHUNK_SIZE:
            raise ValueError("Invalid compact checkpoint chunk")
        expected.remove(chunk)
        accumulated += size
        if accumulated > length:
            raise ValueError("Excess checkpoint chunks")
        chunks.append((chunk, size, codec, content))
    if expected:
        raise ValueError("Missing compact checkpoint chunk")
    # The existing codec checks exact decompressor termination, piece order and both hashes.
    return decode_payload(digest, manifest, chunks)


def decode(db: sqlite3.Connection, kind: str, raw: bytes) -> dict[str, Any]:
    if kind == STORAGE_TYPE:
        kind, raw = _hydrate(db, raw)
    if len(raw) > MAX_PAYLOAD:
        raise ValueError("Oversized checkpoint value")
    if kind == "msgpack":
        value = _unpack(raw)
    elif kind == "null" and raw == b"":
        value = None
    elif kind in {"bytes", "bytearray"}:
        value = raw
    else:
        # JsonPlus pickle and constructor-bearing JSON are not deserialized by this path.
        raise ValueError("Unsupported checkpoint serialization")
    return {
        "encoding": kind,
        "source_digest": payload_digest(kind, raw).hex(),
        "value": _normalize(value),
    }
