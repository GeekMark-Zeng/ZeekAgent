"""Resolve the pinned MCP package; no browser SDK is linked into CoreService."""

import hashlib
import json
import shutil
import sys
from pathlib import Path

from zeekagent.domain.browser_tools import ALLOWED_TOOLS as ALLOWED_TOOLS
from zeekagent.domain.browser_tools import ASSERTION_TOOLS as ASSERTION_TOOLS
from zeekagent.domain.browser_tools import ORIGIN as ORIGIN

MCP_VERSION = "0.0.83"


def runtime_directory() -> Path:
    return Path(__file__).resolve().parents[1] / "builtin/browser_mcp"


def node_executable() -> Path:
    bundled = runtime_directory() / "node.exe"
    found = str(bundled) if bundled.is_file() else shutil.which("node")
    if not found:
        raise OSError("The browser MCP Node runtime is missing. Repair the installation.")
    return Path(found).resolve(strict=True)


def runtime_fingerprint() -> str:
    if sys.platform != "win32":
        raise OSError("Snapshot browser MCP currently requires Windows native isolation.")
    root = runtime_directory()
    package = root / "node_modules/@playwright/mcp/package.json"
    try:
        if json.loads(package.read_text())["version"] != MCP_VERSION:
            raise ValueError("Unexpected MCP package version")
        registry = root / "node_modules/playwright-core/browsers.json"
        webkit = next(
            item
            for item in json.loads(registry.read_text())["browsers"]
            if item["name"] == "webkit"
        )
        browser = (
            root / "node_modules/playwright-core/.local-browsers" / ("webkit-" + webkit["revision"])
        )
        if not (browser / "Playwright.exe").is_file():
            raise ValueError("The matching WebKit installation is absent")
        paths = [
            node_executable(),
            package,
            registry,
            browser / "Playwright.exe",
            root / "launch.cjs",
            root / "preview.cjs",
            root / "package-lock.json",
        ]
        values = [(str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in paths]
        return "sha256:" + hashlib.sha256(json.dumps(values).encode()).hexdigest()
    except (OSError, ValueError, KeyError, StopIteration) as error:
        raise OSError(
            "The pinned Playwright MCP/WebKit runtime is incomplete. Repair the "
            "installation; browser tools never install packages during a task."
        ) from error


def browser_arguments(scenario_json: str) -> list[str]:
    runtime_fingerprint()
    return [
        str(node_executable()),
        str(runtime_directory() / "launch.cjs"),
        str(runtime_directory()),
        scenario_json,
    ]
