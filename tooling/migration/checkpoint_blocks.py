"""Lossless content-addressed transport for repeated, validated checkpoint rows.

The logical stream, its order and SHA-256 are unchanged. The separate signed
layout also binds every block, its position and exact wire representation.
"""

import hashlib
import json
import struct
import zlib
from typing import BinaryIO

MAGIC = b"ZEEKGR2\n"
MIN_CHUNK = 16 * 1024
MAX_CHUNK = 64 * 1024
INLINE_LIMIT = 4096
CACHE_ENTRIES = 262144


def _split(row: bytes):
    # Prefer stable JSON boundaries. Edits to an early dictionary or a
    # changing checkpoint ID then invalidate just the neighboring pieces.
    start = max(row.rfind(b'{"', 0, INLINE_LIMIT), 0)
    if start:
        yield row[:start]
    while start < len(row):
        low, high = start + MIN_CHUNK, min(start + MAX_CHUNK, len(row))
        cut = row.find(b'{"', low, high)
        if cut < 0 and high != len(row):
            cut = row.find(b"\\n", low, high)
        if cut < 0:
            cut = high
        yield row[start:cut]
        start = cut


class BlockWriter:
    def __init__(self, output: BinaryIO):
        self.output = output
        self.blocks = 0
        self.inflated = 0
        self.size = 0
        self.hash = hashlib.sha256()
        self.layout = hashlib.sha256()
        self.recent: dict[bytes, int] = {}
        self._store(MAGIC)

    def _store(self, value):
        if self.output.write(value) != len(value):
            raise OSError("Incomplete checkpoint block")
        self.hash.update(value)
        self.size += len(value)

    def _piece(self, data):
        digest = hashlib.sha256(data).digest()
        previous = self.recent.get(digest)
        if previous is not None:
            return previous
        compressed = zlib.compress(data, level=3)
        value = compressed if len(compressed) < len(data) else data
        self._store(struct.pack("<II32s", len(data), len(value), digest))
        self._store(value)
        self.blocks += 1
        if len(self.recent) >= CACHE_ENTRIES:
            # Limit resident memory even on an effectively incompressible
            # source. Re-emitting a piece is safe; identifiers are positions.
            self.recent.clear()
        self.recent[digest] = self.blocks
        return self.blocks

    def encode(self, kind: str, body: bytes) -> bytes:
        self.inflated += len(body)
        framed = body
        if kind in ("checkpoint", "write") and len(body) > INLINE_LIMIT:
            frame = {
                "$blocks": [self._piece(piece) for piece in _split(body)],
                "length": len(body),
                "sha256": hashlib.sha256(body).hexdigest(),
            }
            framed = (json.dumps(frame, separators=(",", ":")) + "\n").encode()
        self.layout.update(framed)
        return framed

    def metadata(self):
        return {
            "codec": "zeek.graph.zlib.v1",
            "expanded_bytes": self.inflated,
            "blocks": self.blocks,
            "bytes": self.size,
            "sha256": self.hash.hexdigest(),
            "layout_sha256": self.layout.hexdigest(),
        }
