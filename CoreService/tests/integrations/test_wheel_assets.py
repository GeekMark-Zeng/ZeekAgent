"""The public build backend preserves wheel contents and native executable permissions."""

import importlib.util
import zipfile
from pathlib import Path

import pytest


def backend():
    path = Path(__file__).parents[2] / "build_backend.py"
    spec = importlib.util.spec_from_file_location("zeek_build_backend", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_wheel_build_preserves_record_and_executable_asset_modes(tmp_path, monkeypatch):
    module = backend()
    name = "example-1.0-py3-none-any.whl"
    target = tmp_path / name
    with zipfile.ZipFile(target, "w") as archive:
        for path in module.EXECUTABLE_ASSETS:
            archive.writestr(path, b"verified native bytes")
        archive.writestr("example-1.0.dist-info/RECORD", b"unchanged record bytes")
    monkeypatch.setattr(module.build_meta, "build_wheel", lambda *args: name)
    assert module.build_wheel(str(tmp_path)) == name
    with zipfile.ZipFile(target) as archive:
        for path in module.EXECUTABLE_ASSETS:
            assert archive.getinfo(path).external_attr >> 16 == 0o100755
            assert archive.getinfo(path).create_system == 3
            assert archive.read(path) == b"verified native bytes"
        assert archive.read("example-1.0.dist-info/RECORD") == b"unchanged record bytes"
    assert list(tmp_path.iterdir()) == [target]


def test_wheel_build_rejects_missing_platform_assets_without_replacing_original(
    tmp_path, monkeypatch
):
    module = backend()
    name = "example-1.0-py3-none-any.whl"
    target = tmp_path / name
    with zipfile.ZipFile(target, "w") as archive:
        archive.writestr("example-1.0.dist-info/RECORD", b"original")
    original = target.read_bytes()
    monkeypatch.setattr(module.build_meta, "build_wheel", lambda *args: name)
    with pytest.raises(ValueError, match="missing required"):
        module.build_wheel(str(tmp_path))
    assert target.read_bytes() == original
    assert list(tmp_path.iterdir()) == [target]
