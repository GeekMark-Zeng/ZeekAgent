"""Exercise the actual service programs only against a disposable, offline fixture."""

import asyncio
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

from tests.compatibility import native_service
from tests.compatibility.rust_history.legacy_owner import inspect as check_legacy_writer

pytestmark = pytest.mark.skipif(
    os.name != "nt" or os.environ.get("ZEEK_NATIVE_HTTP") != "1",
    reason="Requires the locked legacy framework and both native executables.",
)


def exercise(directory: Path) -> dict[str, float | bool | int]:
    root = directory / "synthetic"
    old = Path(sys.executable)
    migrate = native_service.BIN / "zeekagent-migrate.exe"
    server = native_service.BIN / "zeekagent-server.exe"
    assert not root.exists()
    subprocess.run(
        [old, "-I", "-B", str(Path(__file__).with_name("profile.py")), str(root), "cutover"],
        check=True,
        timeout=90,
    )
    source = root / "core-dev"
    (root / "profile").rename(source)
    candidate = root / "core-dev.native"
    database = source / "zeek.db"
    backup = root / "cold.db"
    original = hashlib.sha256(backup.read_bytes()).digest()
    assert hashlib.sha256(database.read_bytes()).digest() == original

    def run(operation: str, *args: object) -> dict:
        reply = subprocess.run(
            [migrate, operation, "--target", candidate, *args],
            capture_output=True,
            check=True,
            timeout=60,
        )
        return json.loads(reply.stdout)

    before = run(
        "import",
        "--package",
        root / "package",
        "--manifest-sha256",
        (root / "transfer.sha256").read_text("ascii").strip(),
    )
    assert before["stage"] == "review" and not before["review"]["blockers"]
    owned = run(
        "cutover-prepare",
        "--source",
        source,
        "--backup-copy",
        backup,
        "--legacy-program",
        old,
        "--service-program",
        server,
        "--operator",
        "isolated-native-test",
        "--review-sha256",
        before["review_sha256"],
    )
    assert owned["stage"] == "prepared"
    asyncio.run(check_legacy_writer(source, True))
    identity = owned["binding_sha256"]
    assert run("cutover-verify", "--binding-sha256", identity)["stage"] == "verified"
    assert run("cutover-activate", "--binding-sha256", identity)["stage"] == "active"
    metrics: dict[str, float | bool | int] = {}
    for name in ("initial", "restart"):
        started = time.monotonic()
        with native_service.native_client(source) as client:
            elapsed = time.monotonic() - started
            assert elapsed < 60
            metrics[name] = round(elapsed, 3)
            assert native_service.resource(client, "/health")["storage"] == "ready"
            (workspace,) = native_service.resource(client, "/workspaces")["items"]
            (session,) = native_service.resource(client, "/sessions")["items"]
            assert workspace["id"] == session["workspace_id"]
            key = session["id"]
            points = native_service.resource(client, f"/sessions/{key}/checkpoints")["items"]
            assert len(points) == before["review"]["checkpoints"] > 0
            metrics["checkpoints"] = len(points)
            messages = native_service.resource(client, f"/sessions/{key}/messages")["items"]
            assert messages
            metrics["messages"] = len(messages)
            status = native_service.resource(client, f"/runs/{points[0]['source_run_id']}")
            assert status["status"] == "succeeded"
            assert (candidate / "native.sqlite3").is_file()
            assert not (source / "native.sqlite3").exists()
        event = run("cutover-status")
        assert event["stage"] == "active" and event["first_effect"] is None
        metrics["write_observed"] = event["first_write"] is not None
    assert hashlib.sha256(database.read_bytes()).digest() == original
    assert hashlib.sha256(backup.read_bytes()).digest() == original
    asyncio.run(check_legacy_writer(source, True))
    return metrics


def test_labeled_cutover_starts_the_bound_program_without_dispatching_history(tmp_path):
    exercise(tmp_path)
