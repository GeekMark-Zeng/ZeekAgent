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
    monkeypatch.chdir(tmp_path)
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
    monkeypatch.chdir(tmp_path)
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


def test_wheel_excludes_modules_deleted_since_a_previous_build(tmp_path, monkeypatch):
    module = backend()
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(module, "EXECUTABLE_ASSETS", frozenset())
    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname="example"\nversion="1.0"\n'
        '[tool.setuptools.packages.find]\nwhere=["src"]\n',
        encoding="utf-8",
    )
    source = tmp_path / "src/example"
    source.mkdir(parents=True)
    (source / "__init__.py").write_text('VERSION = "current"\n', encoding="utf-8")
    stale = tmp_path / "build/lib/example"
    stale.mkdir(parents=True)
    (stale / "removed.py").write_text('VERSION = "retired"\n', encoding="utf-8")
    output = tmp_path / "dist"
    output.mkdir()
    wheel = module.build_wheel(str(output))
    with zipfile.ZipFile(output / wheel) as archive:
        assert "example/removed.py" not in archive.namelist()
        assert archive.read("example/__init__.py") == (source / "__init__.py").read_bytes()


def test_wheel_refuses_a_redirected_build_cache(tmp_path, monkeypatch):
    module = backend()
    project = tmp_path / "project"
    project.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    preserved = outside / "keep.txt"
    preserved.write_bytes(b"Keep this data")
    monkeypatch.chdir(project)
    resolve = Path.resolve

    def redirected(path, *args, **kwargs):
        return outside if path == project / "build" else resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", redirected)
    with pytest.raises(ValueError, match="build directory must stay within"):
        module.build_wheel(str(tmp_path / "dist"))
    assert preserved.read_bytes() == b"Keep this data"
