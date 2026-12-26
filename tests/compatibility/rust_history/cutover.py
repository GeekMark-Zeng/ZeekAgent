"""Shared command arguments for pairing a stopped synthetic owner with the real service."""

import sys
from pathlib import Path


def prepare_arguments(
    source: Path, backup: Path, server: Path, review: str
) -> tuple[str | Path, ...]:
    return (
        "--source",
        source,
        "--backup-copy",
        backup,
        "--legacy-program",
        Path(sys.executable).resolve(strict=True),
        "--service-program",
        server.resolve(strict=True),
        "--operator",
        "isolated-native-test",
        "--review-sha256",
        review,
    )
