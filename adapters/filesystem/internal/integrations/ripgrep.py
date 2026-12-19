"""Resolve ripgrep and own bounded, noninteractive JSON searches until exit."""

import hashlib
import json
import os
import platform
import re
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import zeekagent.resources
from zeekagent.adapters.filesystem.api.workspace_git import CaptureControl
from zeekagent.adapters.processes.api.process_flags import creation_flags
from zeekagent.domain.errors import ErrorCode, ServiceError

VENDOR_VERSION = "15.2.0"


@dataclass(frozen=True)
class RipgrepBinary:
    path: Path
    source: Literal["vendor", "path"]


def platform_key() -> str:
    machine = platform.machine().lower()
    machine = {"amd64": "x86_64", "aarch64": "arm64"}.get(machine, machine)
    return sys.platform + "-" + machine


def resolve_ripgrep(
    control: CaptureControl, vendor_root: Path | None = None
) -> RipgrepBinary | None:
    root = vendor_root or Path(zeekagent.resources.__file__).parent / "vendor" / "ripgrep"
    directory = root / platform_key()
    binary = directory / ("rg.exe" if os.name == "nt" else "rg")
    manifest = directory / "manifest.json"
    if binary.exists() or manifest.exists():
        try:
            if any(
                path.is_symlink() or path.is_junction()
                for path in (root, directory, binary, manifest)
            ):
                raise ValueError("Vendor paths must not be links.")
            if manifest.stat().st_size > 4096 or binary.stat().st_size > 64 * 1024 * 1024:
                raise ValueError("Vendor assets exceed their limits.")
            record = json.loads(manifest.read_text(encoding="utf-8"))
            if (
                record["version"] != VENDOR_VERSION
                or re.fullmatch("[a-f0-9]{64}", record["sha256"]) is None
            ):
                raise ValueError("Invalid vendor manifest.")
            digest = hashlib.sha256()
            with binary.open("rb") as source:
                while data := source.read(1024 * 1024):
                    control.check()
                    digest.update(data)
            if digest.hexdigest() != record["sha256"]:
                raise ValueError("Vendor digest mismatch.")
            return RipgrepBinary(binary.resolve(), "vendor")
        except (OSError, ValueError, KeyError, TypeError):
            raise ServiceError(
                ErrorCode.DEPENDENCY_UNAVAILABLE,
                "The packaged ripgrep failed integrity verification.",
                503,
            ) from None
    # Windows executable lookup can implicitly search the current directory or
    # accept command scripts via PATHEXT. Only explicit absolute PATH entries
    # and the native executable name are eligible for this controlled utility.
    name = "rg.exe" if os.name == "nt" else "rg"
    for entry in os.get_exec_path():
        control.check()
        directory = Path(entry.strip('"') if os.name == "nt" else entry)
        if not directory.is_absolute():
            continue
        candidate = directory / name
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return RipgrepBinary(candidate.resolve(), "path")
    return None


def search_batch(
    binary: RipgrepBinary,
    root: Path,
    paths: list[str],
    pattern: str,
    *,
    regex: bool,
    case_sensitive: bool,
    limit: int,
    max_file_bytes: int,
    control: CaptureControl,
) -> list[dict[str, Any]]:
    args = [
        str(binary.path),
        "--no-config",
        "--no-ignore",
        "--no-follow",
        "--no-mmap",
        "--max-depth=0",
        "--json",
        "--line-buffered",
        "--threads=1",
        "--sort=path",
        "--path-separator=/",
        "--encoding=utf-8",
        "--max-filesize=" + str(max_file_bytes),
        "--max-count=" + str(limit),
        "--regexp",
        pattern,
    ]
    if not regex:
        args.append("--fixed-strings")
    if not case_sensitive:
        args.append("--ignore-case")
    args.extend(["--", *(["./" + path for path in paths] if paths else ["-"])])
    # Explicit paths come from the service's gitignore-aware inventory. No shell,
    # preprocessors, inherited ripgrep config, or filesystem walking is requested.
    environment = {
        key: value for key, value in os.environ.items() if key.upper() != "RIPGREP_CONFIG_PATH"
    }
    control.check()
    with tempfile.TemporaryDirectory(prefix="zeek-rg-") as temporary:
        out_path = Path(temporary) / "stdout"
        with out_path.open("wb") as output, (Path(temporary) / "stderr").open("w+b") as errors:
            process = subprocess.Popen(
                args,
                cwd=root,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=errors,
                env=environment,
                creationflags=creation_flags(),
            )
            results: list[dict[str, Any]] = []
            pending = b""
            try:
                with out_path.open("rb") as reader:
                    while True:
                        control.check()
                        chunk = reader.read(64 * 1024)
                        pending += chunk
                        while b"\n" in pending:
                            line, pending = pending.split(b"\n", 1)
                            try:
                                event = json.loads(line)
                                if not isinstance(event, dict) or (
                                    event.get("type") == "match"
                                    and not isinstance(event.get("data"), dict)
                                ):
                                    raise ValueError("Invalid search event.")
                            except (ValueError, UnicodeError):
                                raise ServiceError(
                                    ErrorCode.DEPENDENCY_UNAVAILABLE,
                                    "Ripgrep returned malformed JSON output.",
                                    503,
                                ) from None
                            if event.get("type") == "match":
                                results.append(event["data"])
                                if len(results) >= limit:
                                    return results
                        if (
                            len(pending) > 1024 * 1024
                            or output.tell() > 16 * 1024 * 1024
                            or errors.tell() > 65536
                        ):
                            raise ServiceError(
                                ErrorCode.CAPACITY_EXCEEDED,
                                "Search output exceeded its limit; narrow the search.",
                                413,
                            )
                        if process.poll() is not None and not chunk:
                            if pending or process.returncode not in {0, 1}:
                                errors.seek(0)
                                diagnostic = errors.read(65536).decode("utf-8", errors="replace")
                                if regex and "regex parse error:" in diagnostic:
                                    hint = next(
                                        (
                                            line.removeprefix("error:").strip()[:512]
                                            for line in diagnostic.splitlines()
                                            if line.startswith("error:")
                                        ),
                                        "The expression is not supported.",
                                    )
                                    raise ServiceError(
                                        ErrorCode.INVALID_REQUEST,
                                        "Invalid regular expression: " + hint + ". "
                                        "Use Rust regex syntax or regex=false for literal text.",
                                        422,
                                    )
                                raise ServiceError(
                                    ErrorCode.INVALID_REQUEST,
                                    "Ripgrep failed; check the expression and file access.",
                                    422,
                                )
                            return results
                        if not chunk:
                            control.stop.wait(0.02)
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait()
