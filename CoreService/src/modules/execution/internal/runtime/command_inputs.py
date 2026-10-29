"""Reject commands whose declared inputs are absent from their isolated snapshot."""

import posixpath
from pathlib import PureWindowsPath
from typing import Any

from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.processes import CommandInput


def check_command_inputs(snapshot: dict[str, Any], request: CommandInput) -> None:
    manifest = snapshot["manifest"]
    paths = {entry.path.casefold() for entry in manifest.files}
    paths.update(path.casefold() for path in manifest.directories)
    paths.add(".")
    required = list(request.input_paths)
    program = PureWindowsPath(request.program or "").stem.casefold()
    args = request.argv
    suite = (program == "node" and "--test" in args) or (
        program in {"pytest", "vitest", "jest"}
        or program in {"npm", "pnpm", "yarn", "cargo", "dotnet"}
        and "test" in args
        or program in {"python", "python3"}
        and args[:2] == ["-m", "pytest"]
    )
    # Only infer unambiguous direct script arguments. Never parse or execute shell
    # text, eval payloads, or arbitrary code to discover dependencies.
    if program in {"node", "python", "python3"}:
        scripts = args[:1]
        if program == "node" and args[:1] in (["--check"], ["-c"]):
            scripts = args[1:2]
        for arg in scripts:
            if arg.startswith("-") or not arg.endswith((".js", ".mjs", ".cjs", ".py")):
                continue
            value = posixpath.normpath(
                posixpath.join(request.cwd.replace("\\", "/"), arg.replace("\\", "/"))
            )
            if not PureWindowsPath(value).is_absolute() and not value.startswith("../"):
                required.append(value)
    missing = sorted({path for path in required if path.casefold() not in paths})
    blocked = snapshot.get("excluded_task_paths", {})
    missing = sorted(
        set(missing)
        | {
            path
            for path in required
            if any(
                candidate.casefold() == path.casefold()
                or candidate.casefold().startswith(path.casefold() + "/")
                for candidate in blocked
            )
        }
    )
    excluded = snapshot.get("excluded_task_ids", [])
    incomplete = bool(excluded or snapshot.get("excluded_foreign_paths"))
    integrated = incomplete and ("." in required or suite and not request.input_paths)
    if missing or integrated:
        raise ServiceError(
            ErrorCode.DEPENDENCY_CONFLICT,
            "The command's required inputs are not available as an integrated snapshot. "
            "No process was started. Resolve and accept the listed dependencies first, or "
            "declare input_paths for a genuinely independent scoped check. Do not recreate "
            "another developer's missing files or retry the unchanged command.",
            409,
            details={
                "reason": "command_inputs_unavailable",
                "missing_paths": [path for path in missing],
                "excluded_task_ids": excluded,
                "integrated_input": not incomplete,
            },
        )
