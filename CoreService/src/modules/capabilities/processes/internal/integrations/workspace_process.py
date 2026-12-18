"""Run workspace commands inside a pinned native filesystem boundary."""

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Awaitable, Callable
from pathlib import Path
from uuid import uuid4

from zeekagent.modules.capabilities.processes.internal.integrations.native_process import (
    NativeExecutor,
    OutputSink,
    ProcessResult,
    process_environment,
)
from zeekagent.modules.capabilities.processes.internal.integrations.sandbox_capabilities import (
    cached_capability,
)
from zeekagent.modules.capabilities.processes.internal.integrations.shell_runtime import (
    ShellRuntimeUnavailable,
    shell_candidates,
    shell_probe,
)
from zeekagent.modules.capabilities.processes.internal.integrations.windows_validation import (
    ValidationMonitor,
)

MXC_SHA256 = "8a6d1db4dd1846981127d9014741be18b094d07be967765dff6754bda1d40259"
UI_CAPABILITIES = (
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


def workspace_executor_binary() -> Path:
    if sys.platform != "win32":
        raise OSError("Native workspace isolation is unavailable; request explicit host approval.")
    binary = Path(__file__).resolve().parents[5] / "vendor/mxc/win32-x86_64/wxc-exec.exe"
    if not binary.is_file() or hashlib.sha256(binary.read_bytes()).hexdigest() != MXC_SHA256:
        raise OSError("The verified workspace executor is unavailable; repair the installation.")
    return binary


async def probe_workspace_isolation(cwd: Path) -> None:
    """Probe the verified backend without starting any workspace workload."""
    binary = await asyncio.to_thread(workspace_executor_binary)

    async def sink(stream: str, data: bytes) -> None:
        pass

    async def probe() -> None:
        result = await NativeExecutor().run(
            [str(binary), "--probe"], cwd, sink, timeout_seconds=5, max_output_bytes=32768
        )
        try:
            value = json.loads(result.stdout)
            available = value.get("probes", {})
            ui = available.get("uiCapabilities", {})
            supported = (
                result.exit_code == 0
                and result.reason == "completed"
                and value.get("tier") == "base-container"
                and value.get("needsDaclAugmentation") is False
                and available.get("baseContainerApiPresent") is True
                and available.get("baseContainerSupportsDenyPaths") is True
                and all(ui.get(capability) is True for capability in UI_CAPABILITIES)
            )
        except (ValueError, AttributeError):
            supported = False
        if not supported:
            raise OSError(
                "Native workspace isolation is unavailable on this Windows installation. "
                "Request explicit host approval or select an available isolated execution backend."
            )

    await cached_capability(binary, probe)


def command_executable(argv: list[str], cwd: Path) -> Path:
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
    return executable.resolve(strict=True)


def toolchain_roots(
    argv: list[str],
    cwd: Path,
    *,
    denied_paths: tuple[Path, ...] = (),
    workspace_root: Path | None = None,
) -> list[str]:
    executable = command_executable(argv, cwd)
    if any(executable.is_relative_to(path) for path in denied_paths):
        raise OSError("The command executable is inside a denied source workspace.")
    # A selected executable is not permission to read its containing directory. The
    # service runtime and recognized system installations are the only recursive grants.
    candidates = [Path(sys.base_prefix), Path(sys.prefix)]
    if root := os.environ.get("SYSTEMROOT"):
        candidates.append(Path(root))
    for name, directory in (
        ("node", "nodejs"),
        ("pwsh", "PowerShell"),
        ("git", "Git"),
        ("dotnet", "dotnet"),
    ):
        installed = shutil.which(name)
        programs = [Path(installed).resolve(strict=True)] if installed else []
        if executable.stem.casefold() == name:
            programs.append(executable)
        for variable in ("ProgramFiles", "ProgramFiles(x86)"):
            prefix = os.environ.get(variable)
            if prefix is None:
                continue
            trusted = (Path(prefix) / directory).resolve()
            if trusted.is_dir() and any(program.is_relative_to(trusted) for program in programs):
                candidates.append(trusted)
    roots = [str(executable)]
    for candidate in candidates:
        path = candidate.resolve(strict=True)
        overlaps_denied = any(
            path.is_relative_to(denied) or denied.is_relative_to(path) for denied in denied_paths
        )
        if (
            path.is_dir()
            and path != Path(path.anchor)
            and path != Path.home()
            and not overlaps_denied
        ):
            roots.append(str(path))
    if (
        re.fullmatch(r"python(?:w|\d+(?:\.\d+)?)?", executable.stem, re.IGNORECASE)
        and not any(executable.is_relative_to(Path(root)) for root in roots[1:])
        and not (workspace_root is not None and executable.is_relative_to(workspace_root))
    ):
        raise OSError(
            "The selected Python runtime is outside the permitted toolchain roots. "
            "Use program='python' for the service's bundled interpreter, or explicitly "
            "configure a supported isolated runtime. No command was started."
        )
    return sorted(set(roots))


def uses_validation_python(argv: list[str]) -> bool:
    return (
        sys.platform == "win32"
        and bool(argv)
        and Path(argv[0]) == Path(sys.base_prefix) / "python.exe"
    )


def _prepare_python_startup(owned: Path) -> None:
    # Never import a helper from writable scratch or inherit a host PYTHONPATH.
    startup = owned / "validation-python"
    startup.mkdir()
    shutil.copyfile(
        Path(__file__).with_name("validation_tempfiles.py"), startup / "sitecustomize.py"
    )


def workspace_policy(
    argv: list[str],
    root: Path,
    cwd: Path,
    scratch: Path,
    timeout_seconds: float,
    *,
    read_only: bool = False,
    snapshot: bool = False,
    denied_paths: tuple[Path, ...] = (),
) -> dict[str, object]:
    environment = process_environment()
    # Shell text must resolve the same permitted Python as direct tool requests.
    environment["PATH"] = str(Path(sys.base_prefix)) + os.pathsep + environment.get("PATH", "")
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
    startup_paths = []
    if read_only and uses_validation_python(argv):
        # PYTHONIOENCODING sets child stdout/stderr, but text=True in its parent otherwise
        # decodes those pipes using the Windows ANSI code page.
        environment["PYTHONUTF8"] = "1"
        startup = str(scratch.parent / "validation-python")
        if os.pathsep in startup:
            raise ValueError("The validation startup directory must be one Python path.")
        environment["PYTHONPATH"] = startup
        environment["ZEEK_VALIDATION_INPUT_ROOT"] = str(root)
        startup_paths.append(startup)
    if read_only or snapshot:
        # Snapshot manifests contain regular files, never links. Preserve their already
        # resolved paths so Node and its test children do not walk denied drive roots.
        # Do not inherit host NODE_OPTIONS, which can inject arbitrary preload code.
        environment["NODE_OPTIONS"] = "--preserve-symlinks --preserve-symlinks-main"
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
                *startup_paths,
                *(
                    path
                    for path in toolchain_roots(
                        argv, cwd, denied_paths=denied_paths, workspace_root=root
                    )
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
        snapshot: bool = False,
        observe_unittest: bool = False,
        denied_paths: tuple[Path, ...] = (),
    ) -> None:
        self.root = root.resolve(strict=True)
        self.data_dir = data_dir
        self.read_only = read_only
        self.snapshot = snapshot
        self.observe_unittest = observe_unittest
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
        startup = shell_probe(argv)
        node_probe = Path(argv[0]).stem.casefold() == "node" and (self.read_only or self.snapshot)
        if startup is not None or node_probe:
            executable = await asyncio.to_thread(command_executable, argv, cwd)
            if executable.is_relative_to(self.root):
                raise ShellRuntimeUnavailable(
                    "A workspace-controlled interpreter cannot be startup-probed before effect "
                    "admission. Select an installed shell outside the workspace; the workload "
                    "was not started."
                )
        await asyncio.to_thread(
            toolchain_roots, argv, cwd, denied_paths=self.denied_paths, workspace_root=self.root
        )

        async def sink(stream: str, data: bytes) -> None:
            pass

        await probe_workspace_isolation(cwd)
        if node_probe:
            from .node_runtime import (
                probe_arguments,
                validate_probe,
            )

            async def probe_node() -> None:
                probe_executor = WorkspaceExecutor(
                    self.root, self.data_dir, read_only=True, denied_paths=self.denied_paths
                )
                result = await probe_executor.run(
                    probe_arguments(str(executable)),
                    cwd,
                    sink,
                    timeout_seconds=10,
                    max_output_bytes=8192,
                )
                validate_probe(result)

            await cached_capability(
                executable,
                probe_node,
                success_ttl=60,
                failure_ttl=30,
                context=(
                    "node-modules-v1",
                    MXC_SHA256,
                    str(self.data_dir.resolve()),
                    *(str(path) for path in self.denied_paths),
                ),
            )
        if startup is not None:
            # Probe startup cannot create unrecorded workspace effects, even if the runtime
            # behaves unexpectedly. All persistent command effects still require admission.
            probe_executor = WorkspaceExecutor(
                self.root, self.data_dir, read_only=True, denied_paths=self.denied_paths
            )
            result = await probe_executor.run(
                startup.argv,
                cwd,
                sink,
                timeout_seconds=10,
                max_output_bytes=8192,
            )
            startup.validate(result)

    async def prepare_shell(
        self, argv: list[str], cwd: Path, *, timeout_seconds: float
    ) -> list[str]:
        """Select a compatible installed interpreter before admitting workload effects."""
        candidates = await asyncio.to_thread(
            shell_candidates, argv, excluded_roots=(self.root, *self.denied_paths)
        )
        failures = []
        for candidate in candidates:
            try:
                await self.preflight(candidate, cwd, timeout_seconds=timeout_seconds)
            except ShellRuntimeUnavailable as error:
                failures.append(str(error))
            else:
                return candidate
        raise ShellRuntimeUnavailable("\n".join(failures))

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
        # The profile can inherit ACLs that allow contained writes but reject rename/delete.
        # Use an independently owned directory with the OS temp directory's normal semantics.
        # The policy grants only this random directory, never the shared temporary parent.
        parent = await asyncio.to_thread(lambda: Path(tempfile.gettempdir()).resolve(strict=True))
        if any(parent.is_relative_to(path) for path in (self.root, *self.denied_paths)):
            raise ValueError("The private process directory overlaps a source workspace.")
        with tempfile.TemporaryDirectory(prefix="zeek-workspace-", dir=parent) as directory:
            owned = await asyncio.to_thread(Path(directory).resolve, strict=True)
            if not owned.is_relative_to(parent):
                raise ValueError("The private process directory escaped its owner.")
            scratch = owned / "scratch"
            await asyncio.to_thread(scratch.mkdir)
            monitor = None
            if self.read_only and uses_validation_python(argv):
                await asyncio.to_thread(_prepare_python_startup, owned)
                args = argv[2:] if argv[1:2] == ["-B"] else argv[1:]
                if (
                    self.observe_unittest
                    and args[:2] == ["-m", "unittest"]
                    and any(arg == "--verbose" or re.fullmatch("-v+", arg) for arg in args[2:])
                ):
                    monitor = ValidationMonitor(self.root, argv[1:])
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
                snapshot=self.snapshot,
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
                monitor=monitor,
            )
