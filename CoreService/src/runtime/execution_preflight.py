"""Offer observed environment facts before planning execution, without granting access."""

import asyncio
import shutil
import sys
from time import monotonic
from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import SystemMessage
from pydantic import JsonValue

from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import canonical_json
from zeekagent.integrations.native_process import guard_interpreter
from zeekagent.integrations.workspace_process import probe_workspace_isolation

if TYPE_CHECKING:
    from zeekagent.runtime.file_tools import FileToolMiddleware


def runtime_inventory() -> dict[str, JsonValue]:
    """Check known program resolution without executing scripts or exposing host paths."""
    programs: dict[str, JsonValue] = {
        name: "found" if shutil.which(name) else "not_found"
        for name in ("node", "npm", "git", "pwsh", "powershell")
    }
    try:
        guard_interpreter()
    except (OSError, RuntimeError):
        programs["python"] = "not_found"
    else:
        programs["python"] = "found"
    return programs


class ExecutionPreflight:
    def __init__(self) -> None:
        self.expires = 0.0
        self.mode = ""
        self.facts: dict[str, JsonValue] = {}

    async def apply(
        self, source: "FileToolMiddleware", request: ModelRequest[Any]
    ) -> ModelRequest[Any]:
        source.observer.context_diagnostics = [
            item
            for item in source.observer.context_diagnostics
            if item.code != "execution_environment_preflight"
        ]
        names = {tool.name for tool in request.tools if hasattr(tool, "name")}
        if not names.intersection({"run_shell", "run_validation"}):
            return request
        mode = source.configuration.execution_mode
        if self.expires <= monotonic() or self.mode != mode:
            facts: dict[str, JsonValue] = {
                "execution_mode": mode,
                "platform": sys.platform,
                "programs": "container_not_probed",
                "native_isolation": "not_applicable",
                "browser_control": "not_probed; inspect the current tool catalog",
            }
            if mode == "trusted_local":
                facts["programs"] = await asyncio.to_thread(runtime_inventory)
                facts.update(
                    snapshot_network="denied",
                    host_loopback="denied",
                    scratch_lifetime="one command",
                    native_isolation="unavailable",
                )
                try:
                    if sys.platform != "win32":
                        raise OSError(
                            "Fixed-snapshot validation requires Windows native isolation."
                        )
                    await probe_workspace_isolation(
                        source.files.root if source.files is not None else source.settings.data_dir
                    )
                except OSError as error:
                    facts["blocker"] = str(error)
                else:
                    facts["native_isolation"] = "available"
            self.facts, self.mode = facts, mode
            # Cache only observations; the actual dispatch rechecks every permission,
            # ownership boundary, input snapshot, runtime and operation receipt.
            self.expires = monotonic() + (2 if facts.get("blocker") else 15)
        facts = {
            **self.facts,
            "advertised_command_tools": sorted(names & {"run_shell", "run_validation"}),
        }
        message = (
            "Execution environment preflight (observed data, not permission): "
            + canonical_json(facts)
            + "\nProgram presence is not proof that its packages, browser profile or workload "
            "can run inside isolation. The backend probe executes no project code. Reuse "
            "these facts instead of repeated version/discovery commands. Inspect project-local "
            "dependencies only when required. Fixed snapshots deny network and host loopback; "
            "do not invent a browser/DevTools workaround for unavailable capabilities. "
            "There is no host fallback. Required unsupported checks remain blocked. "
            "For a container, host programs say nothing about container availability. "
            "Existing per-command preflight, approvals and scope checks remain authoritative."
        )
        source.observer.context_diagnostics.append(
            Diagnostic(
                code="execution_environment_preflight",
                severity="warning" if facts.get("blocker") else "info",
                message="Execution capabilities were inspected before model dispatch.",
                details=facts,
            )
        )
        original = request.system_message
        blocks: list[Any] = list(original.content_blocks) if original else []
        blocks.append({"type": "text", "text": message})
        return request.override(
            tools=[
                tool
                for tool in request.tools
                if not (getattr(tool, "name", None) == "run_validation" and facts.get("blocker"))
            ],
            system_message=SystemMessage(
                content=blocks,
                additional_kwargs=dict(original.additional_kwargs) if original else {},
            ),
        )
