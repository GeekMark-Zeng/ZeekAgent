"""Persist pre-dispatch validation blockers as evidence, never as execution authority."""

import os
import sys
from pathlib import Path
from typing import TYPE_CHECKING, Any

from pydantic import JsonValue
from sqlalchemy import select

from zeekagent.adapters.processes.api.workspace_process import uses_validation_python
from zeekagent.adapters.storage.api.conversation_tables import messages
from zeekagent.adapters.storage.api.execution_tables import invocations
from zeekagent.adapters.storage.api.history_queries import message_view
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import content_digest
from zeekagent.ports.api.blob_identity import content_digest as bytes_digest

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


def environment_digest(argv: list[str]) -> str:
    executable = Path(argv[0]).resolve()
    entries: list[JsonValue] = []
    for path in (
        executable,
        executable.parent,
        *(
            executable.parent / name
            for name in (
                "hostfxr.dll",
                "hostpolicy.dll",
                "coreclr.dll",
                "pwsh.dll",
                "pwsh.runtimeconfig.json",
            )
        ),
    ):
        try:
            stat = path.stat()
            entries.append({"path": str(path), "mtime_ns": stat.st_mtime_ns, "size": stat.st_size})
        except OSError:
            entries.append({"path": str(path), "mtime_ns": None, "size": None})
    browser = None
    if len(argv) > 1:
        from zeekagent.adapters.browser.api.browser_sdk_runtime import (
            runtime_directory,
            runtime_fingerprint,
        )

        if Path(argv[1]) == runtime_directory() / "launch.cjs":
            import json

            browser = runtime_fingerprint(json.loads(argv[-1]).get("engine", "webview2"))
    return content_digest(
        {
            "runtime": entries,
            "path": [value for value in os.get_exec_path()],
            "platform": sys.platform,
            "snapshot_runtime_revision": "native-toolchains/2",
            **(
                {"python_tempfile_check": 1, "python_utf8": True}
                if uses_validation_python(argv)
                else {}
            ),
            **({"browser_sdk_runtime": browser} if browser else {}),
        }
    )


def unavailable(
    arguments: dict[str, Any], snapshot: dict[str, Any], reason: str, environment: str
) -> ServiceError:
    blocker = {
        "arguments": arguments,
        "snapshot_digest": snapshot["digest"],
        "capture_config_digest": snapshot["capture_config_digest"],
        "reason": reason,
        "command_started": False,
        "environment_digest": environment,
    }
    return ServiceError(
        ErrorCode.DEPENDENCY_UNAVAILABLE,
        "Read-only validation isolation is unavailable. No command was started. "
        "Return a blocked report so the main agent can coordinate this exact check. "
        "Do not repeat the unchanged request or claim a test failure. " + reason,
        503,
        details={"validation_blocker": blocker},
    )


async def blocked_commands(
    tools: "FileToolMiddleware", invocation_id: str | None
) -> list[dict[str, Any]]:
    async with tools.journal.database.engine.connect() as connection:
        values = await connection.scalars(
            message_view(tools.run.session_id, "tool", invocation_id).where(
                messages.c.invocation_id.in_(
                    select(invocations.c.id).where(invocations.c.run_id == tools.run.id)
                )
            )
        )
        found: dict[str, dict[str, Any]] = {}
        for message in values:
            for block in message["content_blocks"]:
                data = block.get("data") or {}
                value = data.get("validation_blocker")
                if block.get("tool_name") not in {
                    "run_validation",
                    "run_browser",
                } or not isinstance(value, dict):
                    continue
                key = content_digest(
                    {
                        k: value[k]
                        for k in (
                            "arguments",
                            "snapshot_digest",
                            "capture_config_digest",
                            "environment_digest",
                        )
                    }
                )
                found[key] = {**value, "id": key}
        return list(found.values())


async def current_blocked_commands(
    tools: "FileToolMiddleware", snapshot: dict[str, Any], invocation_id: str
) -> list[dict[str, Any]]:
    """Keep coordination bound to both the declared input closure and current parent tree."""
    from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
        PipelineSnapshots,
    )
    from zeekagent.verification.snapshot_scopes import closed_manifest

    result = []
    manifest = None
    for item in await blocked_commands(tools, invocation_id):
        if item["capture_config_digest"] != snapshot["capture_config_digest"]:
            continue
        if item["snapshot_digest"] == snapshot["digest"]:
            result.append(item)
            continue
        paths = item.get("arguments", {}).get("input_paths")
        if not isinstance(paths, list) or not paths or not all(isinstance(p, str) for p in paths):
            continue
        if manifest is None:
            manifest = await PipelineSnapshots(tools).manifest(snapshot)
        selected = closed_manifest(manifest, paths)
        if (
            selected is not None
            and bytes_digest(selected.canonical_bytes()) == item["snapshot_digest"]
        ):
            result.append(
                {
                    **item,
                    "input_snapshot_digest": item["snapshot_digest"],
                    "snapshot_digest": snapshot["digest"],
                }
            )
    return result


def pending_commands(state: dict[str, Any]) -> list[dict[str, Any]]:
    previous = set(state.get("coordinated_requests", []))
    found = {}
    for entry in state["reports"].values():
        if entry["report"]["status"] != "blocked" or entry.get("stale"):
            continue
        for value in entry.get("execution_requests", []):
            if value["id"] not in previous:
                found[value["id"]] = value
    return list(found.values())
