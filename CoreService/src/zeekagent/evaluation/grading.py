"""Bounded filesystem checks and independent subprocess-based functional grading."""

import asyncio
import hashlib
import os
import stat
import sys
from pathlib import Path
from typing import Any

from zeekagent.evaluation.cases import Case
from zeekagent.integrations.native_process import NativeExecutor, StreamName, process_environment

IGNORED = {"__pycache__", ".pytest_cache", ".git", ".ruff_cache"}


def inventory(root: Path) -> dict[str, str]:
    result: dict[str, str] = {}
    total = 0
    entries = 0
    for directory, directories, files in os.walk(root, followlinks=False):
        directories[:] = [name for name in directories if name not in IGNORED]
        for name in [*directories, *files]:
            entries += 1
            path = Path(directory) / name
            if entries > 500 or path.is_symlink() or path.is_junction():
                raise ValueError("Evaluation tree has too many entries or contains links")
        for name in files:
            path = Path(directory) / name
            attributes = path.stat()
            if not stat.S_ISREG(attributes.st_mode):
                raise ValueError("Evaluation entries must be regular files")
            if attributes.st_size > 1024 * 1024:
                raise ValueError("Evaluation file exceeds 1 MiB")
            data = path.read_bytes()
            total += len(data)
            if total > 8 * 1024 * 1024:
                raise ValueError("Evaluation tree exceeds 8 MiB")
            result[path.relative_to(root).as_posix()] = hashlib.sha256(data).hexdigest()
    return result


def expected_inventory(case: Case) -> dict[str, str]:
    return {name: hashlib.sha256(text.encode()).hexdigest() for name, text in case.files.items()}


async def grade(
    case: Case, root: Path, original: Path, *, direct_workspace: bool = False
) -> dict[str, Any]:
    if direct_workspace and root != original:
        raise ValueError("Direct grading requires the evaluation workspace itself")
    expected = expected_inventory(case)
    before = inventory(root)
    changes = sorted(
        name for name in before.keys() | expected.keys() if before.get(name) != expected.get(name)
    )
    disallowed = [
        name
        for name in changes
        if name not in case.editable
        and not (
            name not in expected
            and case.id != "greeting"
            and (
                ("/" not in name and name.startswith("test_") and name.endswith(".py"))
                or name.startswith(".plan/")
            )
        )
    ]
    unchanged_original = None if direct_workspace else inventory(original) == expected
    if disallowed or unchanged_original is False:
        return {
            "passed": False,
            "changes": changes,
            "disallowed": disallowed,
            "original_unchanged": unchanged_original,
            "functional": "not_run",
        }

    async def discard(stream: StreamName, data: bytes) -> None:
        pass

    result = await NativeExecutor().run(
        [
            sys.executable,
            "-I",
            "-S",
            "-B",
            str(Path(__file__).with_name("oracle.py")),
            case.id,
            str(root),
        ],
        cwd=root,
        sink=discard,
        timeout_seconds=20,
        max_output_bytes=64 * 1024,
        env=process_environment(),
        stop=asyncio.Event(),
    )
    # Candidate code must not mutate its own sources or the user's original while being graded.
    unchanged_after = None if direct_workspace else inventory(original) == expected
    stable = inventory(root) == before and unchanged_after is not False
    return {
        "passed": result.reason == "completed" and result.exit_code == 0 and stable,
        "changes": changes,
        "disallowed": [],
        "original_unchanged": unchanged_after,
        "functional": result.reason,
        "exit_code": result.exit_code,
        "stable_during_grading": stable,
        "output": (result.stdout + result.stderr).decode("utf-8", errors="replace"),
    }
