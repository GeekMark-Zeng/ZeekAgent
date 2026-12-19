"""Stable byte identities shared by adapters and persistence."""

import hashlib


def content_digest(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()
