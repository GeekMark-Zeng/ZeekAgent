"""Exercise atomic file publication inside the process's private scratch directory."""

import asyncio
import json
import sys
import tempfile
from pathlib import Path

import pytest

from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
    WorkspaceExecutor,
)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native process isolation")
@pytest.mark.parametrize("read_only", [False, True])
async def test_private_scratch_supports_atomic_replace_without_source_access(tmp_path, read_only):
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    original = tmp_path / "original"
    original.mkdir()
    protected = original / "protected.txt"
    protected.write_text("unchanged", encoding="utf-8")
    code = (
        "import json,os\n"
        "from pathlib import Path\n"
        "scratch=Path(os.environ.get('ZEEK_VALIDATION_SCRATCH',os.environ['TEMP']))\n"
        "scratch.mkdir(parents=True,exist_ok=True)\n"
        "source=scratch/'pending.txt'\n"
        "target=scratch/'published.txt'\n"
        "source.write_text('new',encoding='utf-8')\n"
        "target.write_text('old',encoding='utf-8')\n"
        "os.replace(source,target)\n"
        "assert target.read_text(encoding='utf-8')=='new'\n"
        "assert not source.exists()\n"
        "target.unlink()\n"
        "assert not target.exists()\n"
        "try:\n"
        f" Path({str(protected)!r}).write_text('escaped',encoding='utf-8')\n"
        "except PermissionError:\n"
        " print(json.dumps({'published':True,'source_denied':True,'scratch':str(scratch)}))\n"
        "else:\n"
        " raise AssertionError('The original source must remain protected')\n"
    )

    async def sink(stream, data):
        pass

    result = await WorkspaceExecutor(
        candidate,
        tmp_path / "service",
        read_only=read_only,
        denied_paths=(original,),
    ).run(
        [str(Path(sys.base_prefix) / "python.exe"), "-c", code],
        candidate,
        sink,
        timeout_seconds=15,
        max_output_bytes=8192,
    )
    assert result.exit_code == 0, (result.stdout + result.stderr).decode(errors="replace")
    observed = json.loads(result.stdout)
    assert observed["published"] is True
    assert observed["source_denied"] is True
    assert not await asyncio.to_thread(Path(observed["scratch"]).exists)
    assert protected.read_text(encoding="utf-8") == "unchanged"
    assert not list(candidate.iterdir())


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native process isolation")
@pytest.mark.parametrize("denied", [False, True])
async def test_private_scratch_rejects_a_temp_parent_inside_source(tmp_path, monkeypatch, denied):
    candidate = tmp_path / "candidate"
    candidate.mkdir()
    original = tmp_path / "original"
    original.mkdir()
    parent = original if denied else candidate
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(parent))

    async def sink(stream, data):
        raise AssertionError("No workload may start with an overlapping scratch parent")

    executor = WorkspaceExecutor(
        candidate, tmp_path / "service", read_only=True, denied_paths=(original,)
    )
    with pytest.raises(ValueError, match="private process directory overlaps"):
        await executor.run(
            [str(Path(sys.base_prefix) / "python.exe"), "-c", "print('must not run')"],
            candidate,
            sink,
            timeout_seconds=10,
            max_output_bytes=8192,
        )
    assert not list(candidate.iterdir())
    assert not list(original.iterdir())
