"""Node must load real files and test children without widening isolation."""

import json
import shutil
import sys

import pytest

from zeekagent.modules.capabilities.processes.internal.integrations.workspace_process import (
    WorkspaceExecutor,
)


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native isolation")
@pytest.mark.parametrize("module", ["cjs", "mjs"])
async def test_node_test_runner_loads_modules_and_keeps_child_file_boundary(tmp_path, module):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed")
    candidate, original = tmp_path / "candidate", tmp_path / "original"
    candidate.mkdir()
    original.mkdir()
    private = original / "private.txt"
    private.write_text("protected", encoding="utf-8")
    (candidate / f"value.{module}").write_text(
        "module.exports = 42;" if module == "cjs" else "export default 42;",
        encoding="utf-8",
    )
    child = "require('node:fs').writeFileSync(" + json.dumps(str(private)) + ", 'escaped')"
    test = (
        "import test from 'node:test'; import assert from 'node:assert/strict';\n"
        "import fs from 'node:fs'; import {spawnSync} from 'node:child_process';\n"
        f"import value from './value.{module}';\n"
        "test('real module and child isolation', () => {\n"
        "assert.equal(value, 42);\n"
        f"assert.throws(() => fs.readFileSync({json.dumps(str(private))}));\n"
        "assert.throws(() => fs.writeFileSync('source-change.txt', 'forbidden'));\n"
        f"const child=spawnSync(process.execPath, ['-e', {json.dumps(child)}]);\n"
        "assert.notEqual(child.status, 0);\n"
        "fs.writeFileSync(process.env.ZEEK_VALIDATION_SCRATCH + '/receipt.txt', 'ok');\n"
        "});\n"
    )
    (candidate / "check.test.mjs").write_text(test, encoding="utf-8")

    async def sink(stream, data):
        pass

    executor = WorkspaceExecutor(
        candidate, tmp_path / "service", read_only=True, denied_paths=(original,)
    )
    command = [node, "--test", "check.test.mjs"]
    await executor.preflight(command, candidate, timeout_seconds=20)
    result = await executor.run(
        command, candidate, sink, timeout_seconds=20, max_output_bytes=16384
    )
    assert result.exit_code == 0, (result.stdout + result.stderr).decode(errors="replace")
    assert b"real module and child isolation" in result.stdout
    assert private.read_text() == "protected"
    assert not (candidate / "source-change.txt").exists()


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native isolation")
async def test_node_preflight_probes_test_children_once_per_runtime_boundary(tmp_path, monkeypatch):
    node = shutil.which("node")
    if node is None:
        pytest.skip("Node is not installed")
    root = tmp_path / "candidate"
    root.mkdir()
    calls = []
    execute = WorkspaceExecutor.run

    async def observe(self, argv, *args, **kwargs):
        calls.append(argv)
        return await execute(self, argv, *args, **kwargs)

    monkeypatch.setattr(WorkspaceExecutor, "run", observe)
    executor = WorkspaceExecutor(root, tmp_path / "service", read_only=True)
    await executor.preflight([node, "--test", "first.test.mjs"], root, timeout_seconds=20)
    await executor.preflight([node, "--check", "other.js"], root, timeout_seconds=20)
    assert len(calls) == 1
    assert "--test" in calls[0][-1]
    assert not list(root.iterdir())
