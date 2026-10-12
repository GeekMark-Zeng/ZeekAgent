"""Run workspace commands inside a pinned native filesystem boundary."""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import uuid4

from zeekagent.integrations.native_process import (
    NativeExecutor,
    OutputSink,
    ProcessResult,
    process_environment,
)

MXC_SHA256 = "8a6d1db4dd1846981127d9014741be18b094d07be967765dff6754bda1d40259"


def workspace_executor_binary() -> Path:
    if sys.platform != "win32":
        raise OSError("Native workspace isolation is unavailable; request explicit host approval.")
    binary = Path(__file__).resolve().parents[1] / "vendor/mxc/win32-x86_64/wxc-exec.exe"
    if not binary.is_file() or hashlib.sha256(binary.read_bytes()).hexdigest() != MXC_SHA256:
        raise OSError("The verified workspace executor is unavailable; repair the installation.")
    return binary


def toolchain_roots(argv: list[str], cwd: Path) -> list[str]:
    if not argv or any("\x00" in argument for argument in argv):
        raise ValueError("Command arguments must be nonempty and NUL-free.")
    executable = Path(argv[0])
    if not executable.is_absolute():
        found = shutil.which(argv[0], path=os.pathsep.join([str(cwd), os.environ.get("PATH", "")]))
        executable = Path(found) if found is not None else cwd / executable
    if not executable.is_file():
        raise OSError(
            "The command executable is not available in the workspace or tool search path."
        )
    candidates = [Path(sys.base_prefix), Path(sys.prefix), executable.resolve().parent]
    if root := os.environ.get("SYSTEMROOT"):
        candidates.append(Path(root))
    for name in ("node", "python", "python3", "pwsh", "powershell", "git", "dotnet"):
        if installed := shutil.which(name):
            candidates.append(Path(installed).resolve().parent)
    roots = []
    for candidate in candidates:
        path = candidate.resolve(strict=True)
        if path.is_dir() and path != Path(path.anchor) and path != Path.home():
            roots.append(str(path))
    return sorted(set(roots))


def workspace_policy(
    argv: list[str],
    root: Path,
    cwd: Path,
    scratch: Path,
    timeout_seconds: float,
    *,
    read_only: bool = False,
    denied_paths: tuple[Path, ...] = (),
) -> dict[str, object]:
    environment = process_environment()
    environment.update(
        HOME=str(scratch),
        USERPROFILE=str(scratch),
        APPDATA=str(scratch),
        LOCALAPPDATA=str(scratch),
        TEMP=str(scratch),
        TMP=str(scratch),
        TMPDIR=str(scratch),
        PYTHONDONTWRITEBYTECODE="1",
        npm_config_cache=str(scratch / "npm-cache"),
    )
    if read_only:
        environment["ZEEK_VALIDATION_SCRATCH"] = str(scratch)
    return {
        "version": "1.0.0",
        "containerId": "zeek-workspace-" + uuid4().hex,
        "containment": "processcontainer",
        "process": {
            "commandLine": subprocess.list2cmdline(argv),
            "cwd": str(cwd),
            "env": [f"{key}={value}" for key, value in sorted(environment.items())],
            "inheritDefaultEnv": False,
            "timeout": max(1, int(timeout_seconds * 1000)),
        },
        "filesystem": {
            "readwritePaths": [str(scratch)] if read_only else [str(root), str(scratch)],
            "readonlyPaths": [
                *([str(root)] if read_only else []),
                *(
                    path
                    for path in toolchain_roots(argv, cwd)
                    if not Path(path).is_relative_to(root)
                ),
            ],
            "deniedPaths": [
                *([str(root / ".git")] if (root / ".git").exists() else []),
                *(str(path) for path in denied_paths),
            ],
        },
        "network": {
            "egress": {"default": "deny"},
            "ingress": {"default": "deny", "hostLoopback": "deny"},
        },
        # PSEC enforces the path policy; the separate LPAC token option is incompatible with it.
        "processContainer": {
            "capabilities": [],
            "ui": {
                "isolation": "container",
                "desktopSystemControl": False,
                "systemSettings": "none",
                "ime": False,
            },
        },
        "fallback": {"allowDaclMutation": False},
        "lifecycle": {"destroyOnExit": True, "preservePolicy": False},
        # Node and PowerShell need Win32k initialization, but cannot access host UI resources.
        "ui": {"disable": False, "injection": False, "clipboard": "none"},
        "telemetry": {"enabled": False},
    }


class WorkspaceExecutor:
    def __init__(
        self,
        root: Path,
        data_dir: Path,
        *,
        read_only: bool = False,
        denied_paths: tuple[Path, ...] = (),
    ) -> None:
        self.root = root.resolve(strict=True)
        self.data_dir = data_dir
        self.read_only = read_only
        self.denied_paths = tuple(path.resolve(strict=True) for path in denied_paths)
        if any(self.root.is_relative_to(path) for path in self.denied_paths):
            raise ValueError("The candidate directory overlaps a denied source root.")
        if any(self.data_dir.resolve().is_relative_to(path) for path in self.denied_paths):
            raise ValueError("The private scratch directory overlaps a denied source root.")

    async def preflight(self, argv: list[str], cwd: Path, *, timeout_seconds: float) -> None:
        """Fail before a durable operation starts when native isolation cannot enforce policy."""
        if timeout_seconds <= 0:
            raise ValueError("Timeout must be positive.")
        cwd = await asyncio.to_thread(cwd.resolve, strict=True)
        if not cwd.is_dir() or not cwd.is_relative_to(self.root):
            raise ValueError("The command working directory exceeds the workspace boundary.")
        await asyncio.to_thread(toolchain_roots, argv, cwd)
        binary = await asyncio.to_thread(workspace_executor_binary)

        async def sink(stream: str, data: bytes) -> None:
            pass

        probe = await NativeExecutor().run(
            [str(binary), "--probe"],
            cwd,
            sink,
            timeout_seconds=5,
            max_output_bytes=32768,
        )
        try:
            value = json.loads(probe.stdout)
            available = value.get("probes", {})
            ui = available.get("uiCapabilities", {})
            supported = (
                probe.exit_code == 0
                and probe.reason == "completed"
                and value.get("tier") == "base-container"
                and value.get("needsDaclAugmentation") is False
                and available.get("baseContainerApiPresent") is True
                and available.get("baseContainerSupportsDenyPaths") is True
                and all(
                    ui.get(capability) is True
                    for capability in (
                        "canBlockClipboardRead",
                        "canBlockClipboardWrite",
                        "canBlockInputInjection",
                        "canBlockInputMethodChanges",
                        "canBlockExternalUiObjects",
                        "canBlockGlobalUiNamespace",
                        "canBlockDesktopSwitching",
                        "canBlockLogoffOrShutdown",
                        "canBlockSystemParameterChanges",
                        "canBlockDisplaySettingsChanges",
                    )
                )
            )
        except (ValueError, AttributeError):
            supported = False
        if not supported:
            raise OSError(
                "Native workspace isolation is unavailable on this Windows installation. "
                "Request explicit host approval or select an available isolated execution backend."
            )

    async def run(
        self,
        argv: list[str],
        cwd: Path,
        sink: OutputSink,
        *,
        timeout_seconds: float,
        max_output_bytes: int,
        stop: asyncio.Event | None = None,
        started: Callable[[int], Awaitable[None]] | None = None,
    ) -> ProcessResult:
        if timeout_seconds <= 0 or max_output_bytes < 1:
            raise ValueError("Timeout and output limits must be positive.")
        cwd = await asyncio.to_thread(cwd.resolve, strict=True)
        if not cwd.is_dir() or not cwd.is_relative_to(self.root):
            raise ValueError("The command working directory exceeds the workspace boundary.")
        binary = await asyncio.to_thread(workspace_executor_binary)
        parent = await asyncio.to_thread(self.data_dir.resolve)
        parent = parent / "process-sandboxes"
        await asyncio.to_thread(parent.mkdir, parents=True, exist_ok=True)
        parent = await asyncio.to_thread(parent.resolve, strict=True)
        with tempfile.TemporaryDirectory(prefix="workspace-", dir=parent) as directory:
            owned = await asyncio.to_thread(Path(directory).resolve, strict=True)
            if not owned.is_relative_to(parent):
                raise ValueError("The private process directory escaped its owner.")
            scratch = owned / "scratch"
            await asyncio.to_thread(scratch.mkdir)
            # The owner deadline classifies timeout and kills its entire job. The broker's
            # longer deadline is a backstop if that owner disappears before job cleanup.
            policy = await asyncio.to_thread(
                workspace_policy,
                argv,
                self.root,
                cwd,
                scratch,
                timeout_seconds + 5,
                read_only=self.read_only,
                denied_paths=self.denied_paths,
            )
            config = owned / "policy.json"
            await asyncio.to_thread(config.write_text, json.dumps(policy), encoding="utf-8")
            return await NativeExecutor().run(
                [str(binary), str(config)],
                cwd,
                sink,
                timeout_seconds=timeout_seconds,
                max_output_bytes=max_output_bytes,
                stop=stop,
                started=started,
            )
