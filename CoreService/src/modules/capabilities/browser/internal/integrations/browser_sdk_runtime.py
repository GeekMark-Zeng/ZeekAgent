"""Resolve packaged SDK engines without network, host fallback or task-time installs."""

import hashlib
import json
import os
import re
import shutil
import sys
from pathlib import Path

from zeekagent.domain.browser_tools import ASSERTION_TOOLS as ASSERTION_TOOLS

SDK_VERSION = "1.64.1"


def runtime_directory() -> Path:
    return Path(__file__).resolve().parents[5] / "builtin/browser_sdk"


def node_executable() -> Path:
    bundled = runtime_directory() / "node.exe"
    found = str(bundled) if bundled.is_file() else shutil.which("node")
    if not found:
        raise OSError("The packaged browser SDK Node runtime is missing. Repair the installation.")
    return Path(found).resolve(strict=True)


def webview_runtime() -> Path:
    program_files = os.environ.get("ProgramFiles(x86)")
    if not program_files:
        raise OSError("The system WebView2 Runtime is unavailable.")
    parent = Path(program_files) / "Microsoft/EdgeWebView/Application"
    versions = sorted(
        (item for item in parent.iterdir() if re.fullmatch(r"\d+\.\d+\.\d+\.\d+", item.name)),
        key=lambda item: tuple(int(part) for part in item.name.split(".")),
        reverse=True,
    )
    for path in versions:
        if (path / "msedgewebview2.exe").is_file() and not path.is_symlink():
            return path.resolve(strict=True)
    raise OSError("Install or repair the Microsoft WebView2 Runtime before browser validation.")


def runtime_fingerprint(engine: str = "webview2") -> str:
    if sys.platform != "win32":
        raise OSError("Snapshot browser SDK currently requires Windows native isolation.")
    root = runtime_directory()
    try:
        package = root / "node_modules/playwright-core/package.json"
        if json.loads(package.read_text())["version"] != SDK_VERSION:
            raise ValueError("Unexpected browser SDK version")
        paths = [
            node_executable(),
            package,
            root / "package-lock.json",
            root / "launch.cjs",
            root / "actions.cjs",
            root / "observations.cjs",
            root / "schemas.json",
            root / "preview.cjs",
        ]
        if engine == "webview2":
            paths.extend(
                [
                    root / "webview2.cjs",
                    root / "host.exe",
                    root / "host-build.json",
                    webview_runtime() / "msedgewebview2.exe",
                ]
            )
        elif engine == "webkit":
            registry = root / "node_modules/playwright-core/browsers.json"
            version = next(
                item
                for item in json.loads(registry.read_text())["browsers"]
                if item["name"] == "webkit"
            )
            paths.extend(
                [
                    registry,
                    root
                    / "node_modules/playwright-core/.local-browsers"
                    / ("webkit-" + version["revision"])
                    / "Playwright.exe",
                ]
            )
        else:
            raise ValueError(
                "Select webview2 or webkit explicitly; engines never silently fall back."
            )
        values = [(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in paths]
        return "sha256:" + hashlib.sha256(json.dumps(values).encode()).hexdigest()
    except (OSError, ValueError, KeyError, StopIteration) as error:
        raise OSError(
            "The pinned Playwright SDK/"
            + engine
            + " runtime is incomplete. Repair the installation; "
            "tasks never install packages or relax isolation."
        ) from error


def browser_arguments(scenario_json: str) -> list[str]:
    engine = json.loads(scenario_json).get("engine", "webview2")
    runtime_fingerprint(engine)
    return [str(node_executable()), str(runtime_directory() / "launch.cjs"), scenario_json]
