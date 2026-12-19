"""Lossless, content-addressed encoding of native serializer bytes.

Large MessagePack values form stable boundaries, including constructor extension
payloads. No Python objects are instantiated while finding or encoding boundaries.
Unknown or malformed serialization is still preserved as opaque byte chunks.
"""

import hashlib
import zlib
from dataclasses import dataclass

import ormsgpack

STORAGE_TYPE = "zeek-checkpoint/1"
CHUNK_SIZE = 256 * 1024
MIN_VALUE_SIZE = 2048


def _boundaries(data: bytes) -> list[tuple[int, int]]:
    spans: list[tuple[int, int]] = []

    def scan(position: int, end: int, depth: int = 0) -> int:
        if depth > 128 or position >= end:
            raise ValueError("Invalid MessagePack structure")
        tag = data[position]
        position += 1
        count = 0
        if tag <= 0x7F or tag >= 0xE0 or tag in (0xC0, 0xC2, 0xC3):
            return position
        if 0x80 <= tag <= 0x8F:
            count = 2 * (tag & 15)
        elif 0x90 <= tag <= 0x9F:
            count = tag & 15
        elif tag in (0xDC, 0xDD, 0xDE, 0xDF):
            width = 2 if tag in (0xDC, 0xDE) else 4
            if position + width > end:
                raise ValueError("Invalid MessagePack container")
            count = int.from_bytes(data[position : position + width], "big")
            count *= 2 if tag in (0xDE, 0xDF) else 1
            position += width
        elif tag in (0xCA, 0xCB, 0xCC, 0xCD, 0xCE, 0xCF, 0xD0, 0xD1, 0xD2, 0xD3):
            widths = {
                0xCA: 4,
                0xCB: 8,
                0xCC: 1,
                0xCD: 2,
                0xCE: 4,
                0xCF: 8,
                0xD0: 1,
                0xD1: 2,
                0xD2: 4,
                0xD3: 8,
            }
            position += widths[tag]
        else:
            extension = tag in (0xC7, 0xC8, 0xC9, 0xD4, 0xD5, 0xD6, 0xD7, 0xD8)
            if 0xA0 <= tag <= 0xBF:
                size = tag & 31
            elif 0xD4 <= tag <= 0xD8:
                size = 1 << (tag - 0xD4)
            elif tag in (0xC4, 0xC5, 0xC6, 0xC7, 0xC8, 0xC9, 0xD9, 0xDA, 0xDB):
                width = {
                    0xC4: 1,
                    0xC5: 2,
                    0xC6: 4,
                    0xC7: 1,
                    0xC8: 2,
                    0xC9: 4,
                    0xD9: 1,
                    0xDA: 2,
                    0xDB: 4,
                }[tag]
                if position + width > end:
                    raise ValueError("Invalid MessagePack value")
                size = int.from_bytes(data[position : position + width], "big")
                position += width
            else:
                raise ValueError("Unknown MessagePack tag")
            position += int(extension)
            stop = position + size
            if stop > end:
                raise ValueError("Truncated MessagePack value")
            previous = len(spans)
            if extension and size >= MIN_VALUE_SIZE:
                try:
                    if scan(position, stop, depth + 1) != stop:
                        raise ValueError("Opaque extension")
                except ValueError:
                    del spans[previous:]
            if len(spans) == previous and size >= MIN_VALUE_SIZE:
                spans.append((position, stop))
            position = stop
        if count > end - position:
            raise ValueError("Invalid MessagePack item count")
        for _ in range(count):
            position = scan(position, end, depth + 1)
        if position > end:
            raise ValueError("Truncated MessagePack scalar")
        return position

    try:
        if scan(0, len(data)) != len(data):
            return []
    except ValueError:
        return []
    return spans


@dataclass(frozen=True)
class EncodedPayload:
    digest: bytes
    manifest: bytes
    chunks: list[tuple[bytes, int, str, bytes]]


def payload_digest(kind: str, raw: bytes) -> bytes:
    digest = hashlib.sha256(kind.encode() + b"\0")
    digest.update(raw)
    return digest.digest()


def encode_payload(kind: str, raw: bytes) -> EncodedPayload:
    boundaries = _boundaries(raw) if kind == "msgpack" else []
    pieces: list[bytes] = []
    chunks: dict[bytes, tuple[bytes, int, str, bytes]] = {}
    start = 0
    for left, right in [*boundaries, (len(raw), len(raw))]:
        for begin, end in ((start, left), (left, right)):
            for offset in range(begin, end, CHUNK_SIZE):
                value = raw[offset : min(offset + CHUNK_SIZE, end)]
                digest = hashlib.sha256(value).digest()
                pieces.append(digest)
                if digest not in chunks:
                    compressed = zlib.compress(value, level=1)
                    codec, stored = (
                        ("zlib", compressed) if len(compressed) < len(value) else ("raw", value)
                    )
                    chunks[digest] = (digest, len(value), codec, stored)
        start = right
    return EncodedPayload(
        payload_digest(kind, raw), ormsgpack.packb([kind, len(raw), pieces]), list(chunks.values())
    )


def decode_payload(
    digest: bytes, manifest: bytes, chunks: list[tuple[bytes, int, str, bytes]]
) -> tuple[str, bytes]:
    try:
        kind, length, pieces = ormsgpack.unpackb(manifest)
        if not isinstance(kind, str) or not isinstance(length, int) or length < 0:
            raise ValueError("Invalid checkpoint payload header")
        values = {}
        for identifier, size, codec, payload in chunks:
            if not isinstance(size, int) or not 0 < size <= CHUNK_SIZE:
                raise ValueError("Invalid checkpoint chunk size")
            if codec == "zlib":
                decoder = zlib.decompressobj()
                value = decoder.decompress(payload, size + 1)
                if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                    raise ValueError("Invalid compressed checkpoint data")
            elif codec == "raw":
                value = payload
            else:
                raise ValueError("Unknown checkpoint compression")
            if len(value) != size or hashlib.sha256(value).digest() != identifier:
                raise ValueError("Checkpoint chunk digest mismatch")
            values[identifier] = value
        if sum(len(values[piece]) for piece in pieces) != length:
            raise ValueError("Checkpoint payload length mismatch")
        raw = b"".join(values[piece] for piece in pieces)
        if len(raw) != length or payload_digest(kind, raw) != digest:
            raise ValueError("Checkpoint payload digest mismatch")
        return kind, raw
    except (KeyError, TypeError, zlib.error) as error:
        raise ValueError(
            "Checkpoint data is missing or corrupt; recovery was not replayed."
        ) from error
