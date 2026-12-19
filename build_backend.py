"""Setuptools backend preserving native asset executable modes on every build host."""

import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Any

from setuptools import build_meta
from setuptools.build_meta import build_editable as build_editable
from setuptools.build_meta import build_sdist as build_sdist
from setuptools.build_meta import get_requires_for_build_editable as get_requires_for_build_editable
from setuptools.build_meta import get_requires_for_build_sdist as get_requires_for_build_sdist
from setuptools.build_meta import get_requires_for_build_wheel as get_requires_for_build_wheel
from setuptools.build_meta import (
    prepare_metadata_for_build_editable as prepare_metadata_for_build_editable,
)
from setuptools.build_meta import (
    prepare_metadata_for_build_wheel as prepare_metadata_for_build_wheel,
)

EXECUTABLE_ASSETS = frozenset(
    {
        "zeekagent/resources/vendor/ripgrep/win32-x86_64/rg.exe",
        "zeekagent/resources/vendor/ripgrep/darwin-x86_64/rg",
        "zeekagent/resources/vendor/ripgrep/darwin-arm64/rg",
        "zeekagent/resources/vendor/ripgrep/linux-x86_64/rg",
        "zeekagent/resources/vendor/mxc/win32-x86_64/wxc-exec.exe",
    }
)


def build_wheel(
    wheel_directory: str,
    config_settings: dict[str, Any] | None = None,
    metadata_directory: str | None = None,
) -> str:
    root = Path.cwd().resolve()
    build_directory = root / "build"
    if build_directory.is_symlink() or build_directory.resolve() != build_directory:
        raise ValueError("The generated build directory must stay within the project.")
    if build_directory.exists():
        shutil.rmtree(build_directory)
    name = build_meta.build_wheel(wheel_directory, config_settings, metadata_directory)
    destination = Path(wheel_directory) / name
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            dir=wheel_directory, suffix=".whl", delete=False
        ) as stream:
            temporary = Path(stream.name)
        with zipfile.ZipFile(destination) as source, zipfile.ZipFile(temporary, "w") as output:
            missing = EXECUTABLE_ASSETS - set(source.namelist())
            if missing:
                raise ValueError("The wheel is missing required native platform assets.")
            for item in source.infolist():
                if item.filename in EXECUTABLE_ASSETS:
                    item.create_system = 3
                    item.external_attr = (0o100755 << 16) | (item.external_attr & 0xFFFF)
                output.writestr(item, source.read(item.filename))
        os.replace(temporary, destination)
        temporary = None
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return name
