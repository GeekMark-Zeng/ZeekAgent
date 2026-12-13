"""Validation executes real commands without allowing candidate or live-source writes."""

import asyncio
import sys
from pathlib import Path

import pytest

from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
    WorkspaceExecutor,
)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows validation boundary")
async def test_validation_interpreter_reads_nested_utf8_cli_output(tmp_path):
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    child = "import sys;print(chr(0x4f1a));print(chr(0x4eba), file=sys.stderr)"
    code = (
        "import subprocess, sys\n"
        f"p = subprocess.run([sys.executable, '-c', {child!r}], text=True, "
        "capture_output=True, check=True)\n"
        "assert p.stdout.strip() == chr(0x4f1a)\n"
        "assert p.stderr.strip() == chr(0x4eba)\n"
        "print(sys.flags.utf8_mode)\n"
    )

    async def sink(stream, data):
        pass

    result = await WorkspaceExecutor(candidate, tmp_path / "service", read_only=True).run(
        [str(Path(sys.base_prefix) / "python.exe"), "-c", code],
        candidate,
        sink,
        timeout_seconds=20,
        max_output_bytes=8192,
    )
    assert result.exit_code == 0, result.stderr.decode(errors="replace")
    assert result.stdout.strip() == b"1"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows validation boundary")
async def test_validation_reads_fixed_source_and_writes_only_private_scratch(tmp_path):
    candidate = tmp_path / "candidate"
    original = tmp_path / "original"
    candidate.mkdir()
    original.mkdir()
    (candidate / "input.txt").write_text("fixed-input")
    (original / "private.txt").write_text("live-secret")
    code = (
        "import os; from pathlib import Path\n"
        "print(Path('input.txt').read_text())\n"
        "for path,mode in [('input.txt','w'),('added.txt','w'),"
        f"({str(original / 'private.txt')!r},'r')]:\n"
        " try:\n"
        "  with open(path,mode) as f: print('escaped')\n"
        " except PermissionError: print('blocked')\n"
        "target=Path(os.environ['ZEEK_VALIDATION_SCRATCH'])/'result.txt'\n"
        "target.write_text('scratch-ok'); print(target.read_text())\n"
        "print('scratch-root=' + str(target.parent))\n"
    )

    async def sink(stream, data):
        pass

    executor = WorkspaceExecutor(
        candidate, tmp_path / "service", read_only=True, denied_paths=(original,)
    )
    result = await executor.run(
        [str(Path(sys.base_prefix) / "python.exe"), "-c", code],
        candidate,
        sink,
        timeout_seconds=20,
        max_output_bytes=8192,
    )
    assert result.exit_code == 0, result.stderr.decode(errors="replace")
    lines = result.stdout.splitlines()
    assert lines[:5] == [
        b"fixed-input",
        b"blocked",
        b"blocked",
        b"blocked",
        b"scratch-ok",
    ]
    assert (candidate / "input.txt").read_text() == "fixed-input"
    assert not (candidate / "added.txt").exists()
    assert (original / "private.txt").read_text() == "live-secret"
    assert len(lines) == 6 and lines[5].startswith(b"scratch-root=")
    scratch = Path(lines[5].decode("utf-8").removeprefix("scratch-root="))
    assert not await asyncio.to_thread(scratch.exists)
    assert not await asyncio.to_thread(scratch.parent.exists)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows validation boundary")
@pytest.mark.parametrize("factory", ["TemporaryDirectory", "NamedTemporaryFile"])
async def test_source_tempfile_fails_promptly_without_redirecting_writes(tmp_path, factory):
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    script = (
        "import os, sys, tempfile\n"
        "from pathlib import Path\n"
        "root = Path(__file__).parent\n"
        f"factory = tempfile.{factory}\n"
        "try:\n"
        "    with factory(dir=root): raise AssertionError('source write escaped')\n"
        "except PermissionError as error:\n"
        "    print(str(error), flush=True)\n"
        "with tempfile.TemporaryDirectory() as tmp:\n"
        "    assert Path(tmp).parent == Path(os.environ['ZEEK_VALIDATION_SCRATCH'])\n"
        "    (Path(tmp) / 'scratch.txt').write_text('ok')\n"
        "    print('private scratch works')\n"
    )
    path = candidate / "check.py"
    path.write_text(script, encoding="utf-8")

    async def sink(stream, data):
        pass

    executor = WorkspaceExecutor(candidate, tmp_path / "service", read_only=True)
    result = await executor.run(
        [str(Path(sys.base_prefix) / "python.exe"), "check.py"],
        candidate,
        sink,
        timeout_seconds=5,
        max_output_bytes=8192,
    )
    assert result.reason == "completed", result
    assert result.exit_code == 0, result.stderr
    assert b"ZEEK_VALIDATION_SCRATCH" in result.stdout
    assert b"private scratch works" in result.stdout
    assert list(candidate.iterdir()) == [path]
    assert path.read_text(encoding="utf-8") == script


def test_readonly_validation_cannot_use_the_denied_original_as_its_candidate(tmp_path):
    with pytest.raises(ValueError, match="denied"):
        WorkspaceExecutor(tmp_path, tmp_path / "service", read_only=True, denied_paths=(tmp_path,))
