"""Discover each installed module from the explicit package roots in pyproject.toml."""

import tomllib
from collections.abc import Iterator
from pathlib import Path


def package_roots(root: Path) -> dict[str, str]:
    with (root / "pyproject.toml").open("rb") as stream:
        return dict(tomllib.load(stream)["tool"]["setuptools"]["package-dir"])


def sources(root: Path, packages: dict[str, str]) -> Iterator[tuple[str, Path]]:
    """Return installed names and source paths, without importing product code."""
    for name, directory in packages.items():
        base = root / directory
        for path in sorted(base.rglob("*.py")):
            relative = path.relative_to(base).with_suffix("")
            if relative.name == "__init__":
                relative = relative.parent
            yield ".".join((name, *relative.parts)), path
