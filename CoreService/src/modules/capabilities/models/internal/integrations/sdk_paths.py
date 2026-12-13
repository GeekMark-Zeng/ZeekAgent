"""Shared directory for immutable SDK environments and their selection pointers."""

from pathlib import Path


def runtime_root(data_dir: Path) -> Path:
    return data_dir.resolve() / "provider-runtimes"
