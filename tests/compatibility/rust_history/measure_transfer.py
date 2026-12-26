"""Measure migration I/O on a disposable, offline legacy profile. No live profile argument."""

import argparse
import asyncio
import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from contextlib import closing
from pathlib import Path

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from langgraph.checkpoint.base import empty_checkpoint
from langgraph.checkpoint.sqlite import SqliteSaver

from tests.compatibility.rust_history.current26 import capture, stopped_copy
from tests.compatibility.rust_history.cutover import prepare_arguments
from tooling.migration.profile_export import export_profile


def _measure(executable: Path, *args: str | Path) -> tuple[dict, dict]:
    start = time.perf_counter()
    peak = None
    with subprocess.Popen([executable, *args], stdout=subprocess.PIPE) as step:
        raw, _ = step.communicate(timeout=3600)
        if step.returncode:
            raise RuntimeError(f"Stage {args[0]} failed")
        if os.name == "nt":
            import win32process

            peak = win32process.GetProcessMemoryInfo(int(step._handle))["PeakWorkingSetSize"]
    return json.loads(raw), {"seconds": time.perf_counter() - start, "peak_bytes": peak}


def run(executable: Path, checkpoints: int) -> dict:
    if not executable.is_file() or not 1 <= checkpoints <= 4096:
        raise ValueError("Expected a built offline CLI and 1 to 4096 synthetic checkpoints")
    with tempfile.TemporaryDirectory(prefix="zeek-history-scale-") as scratch:
        parent = Path(scratch)
        database = asyncio.run(capture(parent, finished=True))
        with closing(sqlite3.connect(database)) as db:
            saver = SqliteSaver(db)
            config = {
                "configurable": {"thread_id": "independent-local-history", "checkpoint_ns": ""}
            }
            for number in range(checkpoints):
                point = empty_checkpoint()
                point["channel_values"]["note"] = (
                    hashlib.sha256(str(number).encode()).hexdigest() * 1024
                )
                config = saver.put(config, point, {"step": number, "source": "loop"}, {})
                saver.put_writes(config, [("note", number)], f"task-{number}")
            db.commit()
            db.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        copy = stopped_copy(database)
        assets = parent / "assets"
        assets.mkdir()
        shutil.copytree(parent / "profile" / "blobs", assets / "blobs")
        shutil.copyfile(parent / "profile" / "config.yaml", assets / "config.yaml")
        package = parent / "handoff"
        target = parent / "target"
        original = copy.stat().st_size
        start = time.perf_counter()
        digest = export_profile(copy, assets, package)
        elapsed = time.perf_counter() - start
        result, project = _measure(
            executable,
            "import",
            "--package",
            package,
            "--target",
            target,
            "--manifest-sha256",
            digest,
        )
        if result["review"]["blockers"] or result["review"]["graph"]["checkpoint"] < checkpoints:
            raise RuntimeError("The profile was not completely projected")
        anchor = result["review_sha256"]
        check, verify = _measure(
            executable, "verify-profile", "--target", target, "--review-sha256", anchor
        )
        if check["integrity"] != "verified":
            raise RuntimeError("Review failed")
        server = executable.with_name(f"zeekagent-server{executable.suffix}")
        prepared, prepare = _measure(
            executable,
            "cutover-prepare",
            "--target",
            target,
            *prepare_arguments(database.parent, copy, server, anchor),
        )
        if prepared["stage"] != "prepared":
            raise RuntimeError("Cutover preparation failed")
        pair = ("--target", target, "--binding-sha256", prepared["binding_sha256"])
        reviewed, confirm = _measure(executable, "cutover-verify", *pair)
        if reviewed["stage"] != "verified":
            raise RuntimeError("The paired review failed")
        live, activate = _measure(executable, "cutover-activate", *pair)
        if live["stage"] != "active":
            raise RuntimeError("Activation was refused")
        return {
            "synthetic_checkpoints": checkpoints,
            "original_bytes": original,
            "package_bytes": sum(
                path.stat().st_size for path in package.rglob("*") if path.is_file()
            ),
            "projected_bytes": (target / "native.sqlite3").stat().st_size,
            "export_seconds": elapsed,
            "import": project,
            "verify": verify,
            "cutover_prepare": prepare,
            "cutover_verify": confirm,
            "activate": activate,
        }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--cli", type=Path, required=True)
    parser.add_argument("--checkpoints", type=int, default=1024)
    params = parser.parse_args()
    print(json.dumps(run(params.cli.resolve(strict=True), params.checkpoints)))
