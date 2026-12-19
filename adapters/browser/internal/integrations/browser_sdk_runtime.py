"""Resolve packaged SDK engines without network, host fallback or task-time installs."""

import hashlib
import json
import shutil
import sys
from pathlib import Path

from pydantic import JsonValue

import zeekagent.resources
from zeekagent.domain.browser_tools import ALLOWED_TOOLS, BrowserScenario
from zeekagent.domain.browser_tools import ASSERTION_TOOLS as ASSERTION_TOOLS
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.schema_validation import schema_validation_message

SDK_VERSION = "1.66.0"

SHARED_ASSETS = (
    "actions.cjs",
    "form-evidence.cjs",
    "stored-backup.cjs",
    "observations.cjs",
    "schemas.json",
    "preview.cjs",
    "scenario-runner.cjs",
    "electron.cjs",
    "electron-touch.cjs",
    "electron-dialogs.cjs",
    "dialogs.cjs",
    "file-selection.cjs",
)


def shared_assets_digest() -> str:
    digest = hashlib.sha256()
    for name in SHARED_ASSETS:
        digest.update((name + "\0").encode())
        digest.update((runtime_directory() / name).read_bytes())
    return digest.hexdigest()


def runtime_directory() -> Path:
    return Path(zeekagent.resources.__file__).parent / "browser_sdk"


def browser_action_schema(name: str) -> dict[str, object] | None:
    """Read one pinned action contract without preparing a renderer or workspace."""
    if name not in ALLOWED_TOOLS:
        return None
    schemas = json.loads((runtime_directory() / "schemas.json").read_text(encoding="utf-8"))
    schema = schemas.get(name)
    if not isinstance(schema, dict):
        raise OSError("The packaged browser action schema is missing. Repair the installation.")
    return schema


def node_executable() -> Path:
    bundled = runtime_directory() / "node.exe"
    found = str(bundled) if bundled.is_file() else shutil.which("node")
    if not found:
        raise OSError("The packaged browser SDK Node runtime is missing. Repair the installation.")
    return Path(found).resolve(strict=True)


def runtime_fingerprint(engine: str = "chromium") -> str:
    if engine == "chromium":
        return "sha256:" + shared_assets_digest()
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
            root / "form-evidence.cjs",
            root / "stored-backup.cjs",
            root / "observations.cjs",
            root / "schemas.json",
            root / "preview.cjs",
            root / "scenario-runner.cjs",
            root / "dialogs.cjs",
            root / "file-selection.cjs",
        ]
        if engine == "webkit":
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
            raise ValueError("This browser engine was retired; no fallback is admitted.")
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
    scenario = BrowserScenario.model_validate_json(scenario_json)
    schemas = json.loads((runtime_directory() / "schemas.json").read_text(encoding="utf-8"))
    for index, call in enumerate(scenario.calls):
        schema = schemas.get(call.tool)
        if not isinstance(schema, dict):
            raise OSError("The packaged browser action schema is missing. Repair the installation.")
        problem = schema_validation_message(
            schema, call.arguments, path=f"calls[{index}].arguments"
        )
        if problem:
            details: dict[str, JsonValue] = {
                "step": index,
                "tool": call.tool,
                "argument_schema": schema,
            }
            undeclared = (
                call.arguments.keys() - schema.get("properties", {}).keys()
                if schema.get("additionalProperties") is False
                else set()
            )
            if "requirement" in undeclared:
                source = f"calls[{index}].arguments.requirement"
                target = f"calls[{index}].requirement"
                details.update(misplaced_field=source, declared_field=target)
                problem += f" Remove {source}. Declare the requirement once at {target}."
            if call.tool == "browser_evaluate" and "expected" in undeclared:
                problem += (
                    f" Remove calls[{index}].arguments.expected for observation only."
                    " To assert the result, use browser_verify_expression"
                    " with function and expected."
                )
            raise ServiceError(
                ErrorCode.INVALID_REQUEST,
                problem
                + " No browser action or snapshot preparation was performed.\n"
                + "Local argument schema for "
                + call.tool
                + ": "
                + json.dumps(schema, separators=(",", ":"))
                + "\nCorrect this action and reissue the scenario; no values were inferred.",
                422,
                details=details,
            )
    runtime_fingerprint(scenario.engine)
    return [str(node_executable()), str(runtime_directory() / "launch.cjs"), scenario_json]
