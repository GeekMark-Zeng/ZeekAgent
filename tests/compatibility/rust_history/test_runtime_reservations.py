"""Only synthetic directories and a controlled loopback tool request are used."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from tests.compatibility import native_service
from tests.compatibility.rust_history.test_native_resume import Transfer
from tests.compatibility.rust_history.test_native_resume import pytestmark as native_only
from tests.compatibility.test_native_external_files import digest, finished, requested

pytestmark = native_only
MODULE = "Lib/site-packages/zeekagent/service/api/app.py"
CONTENTS = b"Retained service code."


def configured(root):
    original = root / "synthetic"
    subprocess.run(
        [
            sys.executable,
            "-I",
            "-B",
            str(Path(__file__).with_name("profile.py")),
            original,
            "cutover",
        ],
        check=True,
        timeout=90,
    )
    # Seal a representative old installation. The only executable started
    # by the client is the real native server from the selected test build.
    runtime = root / "old" / "core-runtime"
    module = runtime / MODULE
    module.parent.mkdir(parents=True)
    module.write_bytes(CONTENTS)
    for name in (
        "core",
        "supervisor",
        "sdk_rebase",
        "monitor",
        "provider_runtime",
        "browser_worker",
    ):
        (runtime / f"studio_{name}.py").write_bytes(b"Legacy entry point.")
    (runtime / "python.exe").write_bytes(b"Synthetic interpreter.")
    receipt = {
        "target": "x86_64-pc-windows-msvc",
        "sourceHash": "3a" * 32,
        "python": "3.12.16",
        "coreWheel": "zeekagent-1.0-py3-none-any.whl",
    }
    (runtime / "studio-runtime.json").write_text(json.dumps(receipt), encoding="ascii")
    run = Transfer(root).command
    target = ("--target", root / "profile")
    review = run(
        "import",
        *target,
        "--package",
        original / "package",
        "--manifest-sha256",
        (original / "transfer.sha256").read_text("ascii").strip(),
    )
    arguments = (
        "cutover-prepare",
        *target,
        "--source",
        original / "profile",
        "--backup-copy",
        original / "cold.db",
        "--legacy-program",
        runtime / "python.exe",
        "--service-program",
        native_service.BIN / "zeekagent-server.exe",
        "--review-sha256",
        review["review_sha256"],
        "--operator",
        "offline-test",
    )
    return run, target, arguments, module


def observed(root):
    run, target, arguments, module = configured(root)
    pair = run(*arguments)
    options = (*target, "--binding-sha256", pair["binding_sha256"])
    assert run("cutover-verify", *options)["stage"] == "verified"
    assert run("cutover-activate", *options)["stage"] == "active"
    return module


@pytest.mark.parametrize("tool", ["read", "write"])
def test_full_access_cannot_repurpose_a_retained_legacy_module(tmp_path, tool):
    module = observed(tmp_path)
    arguments = {"path": str(module)}
    if tool == "write":
        arguments.update(content="Changed.", expected_digest=digest(CONTENTS))
    with requested(tmp_path, tool, arguments, permission="full") as case:
        assert "error" in finished(case)
        assert CONTENTS.decode() not in json.dumps(case.requests)
        assert module.read_bytes() == CONTENTS


def test_registration_waits_for_a_release_that_already_cleared_preflight(tmp_path):
    import ctypes
    from ctypes import wintypes

    run, target, arguments, _ = configured(tmp_path)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateMutexW.argtypes = (wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateMutexW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    updating = kernel.CreateMutexW(None, False, r"Global\dev.zeekagent.studio.ReplacingRuntime.v1")
    assert updating
    try:
        run(*arguments, rejected=True)
        assert not (tmp_path / "synthetic" / "profile" / "restore.pending.json").exists()
    finally:
        assert kernel.CloseHandle(updating)
    prepared = run(*arguments)
    assert prepared["stage"] == "prepared"
    rolled_back = run("cutover-rollback", *target, "--binding-sha256", prepared["binding_sha256"])
    assert rolled_back["stage"] == "retired"
