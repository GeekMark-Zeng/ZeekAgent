"""Canonical JSON for stable content digests and immutable snapshots."""

import hashlib
import json
from datetime import UTC, datetime
from uuid import uuid4

from pydantic import JsonValue


def new_id(prefix: str) -> str:
    return prefix + "_" + uuid4().hex


def utc_now() -> datetime:
    return datetime.now(UTC)


def canonical_json(value: JsonValue) -> str:
    return json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    )


def sha256_hex(value: JsonValue) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def content_digest(value: JsonValue) -> str:
    return "sha256:" + sha256_hex(value)
