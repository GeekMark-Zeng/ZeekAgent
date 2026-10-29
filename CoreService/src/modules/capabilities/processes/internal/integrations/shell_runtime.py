"""Recognize shell startup separately from commands that may produce effects."""

import os
import shutil
from dataclasses import dataclass
from pathlib import Path

from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    ProcessResult,
)

READY_PREFIX = "ZEEK_SHELL_READY:"
DEFAULT_DRIVE_WARNING = (
    "Attempting to perform the InitializeDefaultDrives operation on the 'FileSystem' "
    "provider failed."
)


class ShellRuntimeUnavailable(OSError):
    """The selected interpreter failed a harmless isolated startup probe."""


@dataclass(frozen=True)
class ShellProbe:
    family: str
    argv: list[str]

    def validate(self, result: ProcessResult) -> None:
        lines = result.stdout.decode("utf-8", errors="replace").splitlines()
        ready = next((line for line in lines if line.startswith(READY_PREFIX)), None)
        diagnostic = result.stderr.decode("utf-8", errors="replace").strip()
        # Inaccessible mapped drives are expected under deny-by-default isolation.
        # Accept only this exact warning, and only after the local filesystem probe
        # completed. Other diagnostics, failed probes, and nonzero exits remain errors.
        harmless_drive_warning = self.family == "PowerShell" and diagnostic == DEFAULT_DRIVE_WARNING
        if (
            result.reason == "completed"
            and result.exit_code == 0
            and ready is not None
            and (not diagnostic or harmless_drive_warning)
        ):
            return
        runtime = ready.removeprefix(READY_PREFIX)[:80] if ready else "unknown version"
        diagnostic = diagnostic[:1000]
        raise ShellRuntimeUnavailable(
            f"{self.family} ({self.argv[0]}; {runtime}) cannot initialize inside the "
            "workspace sandbox. The workload was not started. Use program and argv for "
            "direct execution, or select a working shell before preparing a new command. "
            "Do not reinterpret an existing script using another shell. "
            + (diagnostic or f"Startup probe ended with {result.reason}/{result.exit_code}.")
        )


def shell_probe(argv: list[str]) -> ShellProbe | None:
    if not argv:
        return None
    name = Path(argv[0]).stem.casefold()
    if name in {"pwsh", "powershell"}:
        return ShellProbe(
            "PowerShell",
            [
                argv[0],
                "-NoLogo",
                "-NoProfile",
                "-NonInteractive",
                "-Command",
                "$ErrorActionPreference='Stop';"
                "$null=Get-Item -LiteralPath . -ErrorAction Stop;"
                f"[Console]::Out.WriteLine('{READY_PREFIX}' + "
                "$PSVersionTable.PSVersion.ToString())",
            ],
        )
    if name == "cmd":
        return ShellProbe("CMD", [argv[0], "/d", "/s", "/c", f"echo {READY_PREFIX}cmd"])
    if name in {"bash", "sh"}:
        return ShellProbe(name, [argv[0], "-c", f"printf '%s\\n' '{READY_PREFIX}{name}'"])
    return None


def shell_candidates(argv: list[str], *, excluded_roots: tuple[Path, ...]) -> list[list[str]]:
    """Try installed copies of the same interpreter, never another script language."""
    if shell_probe(argv) is None:
        return [argv]
    candidates = [argv]
    seen = {str(Path(argv[0]).resolve()).casefold()}
    executable_name = Path(argv[0]).name
    directories = list(os.get_exec_path())
    if Path(executable_name).stem.casefold() == "pwsh":
        # Portable PATH entries may omit access to their adjacent runtime libraries.
        # Discover the standard installation independently, without trusting arbitrary
        # executable parents or changing the script language.
        directories.extend(
            str(Path(prefix) / "PowerShell" / "7")
            for variable in ("ProgramFiles", "ProgramFiles(x86)")
            if (prefix := os.environ.get(variable))
        )
    for entry in directories:
        # Empty/relative PATH entries depend on the caller's directory, not an installed runtime.
        directory = Path(entry)
        if not entry or not directory.is_absolute():
            continue
        found = shutil.which(executable_name, path=str(directory))
        if found is None:
            continue
        path = Path(found).resolve(strict=True)
        identity = str(path).casefold()
        if identity in seen or any(path.is_relative_to(root) for root in excluded_roots):
            continue
        seen.add(identity)
        candidates.append([str(path), *argv[1:]])
    return candidates
