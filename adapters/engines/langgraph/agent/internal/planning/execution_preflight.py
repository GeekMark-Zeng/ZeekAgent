"""Offer observed environment facts before planning execution, without granting access."""

import asyncio
import shutil
import sys
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from contextvars import Context
from time import monotonic
from typing import TYPE_CHECKING, Any

from langchain.agents.middleware import ModelRequest
from langchain_core.messages import SystemMessage
from pydantic import JsonValue

from zeekagent.adapters.processes.api.native_process import guard_interpreter
from zeekagent.adapters.processes.api.workspace_process import probe_workspace_isolation
from zeekagent.domain.models import Diagnostic
from zeekagent.domain.serialization import canonical_json

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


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


_probes: dict[asyncio.AbstractEventLoop, asyncio.Task[dict[str, JsonValue]]] = {}


async def _programs() -> dict[str, JsonValue]:
    """Share only an in-flight host PATH scan. Never share a workspace or permission probe."""
    loop = asyncio.get_running_loop()
    task = _probes.get(loop)
    if task is None or task.done():
        task = loop.create_task(asyncio.to_thread(runtime_inventory), context=Context())
        _probes[loop] = task

        def retire(completed: asyncio.Task[dict[str, JsonValue]]) -> None:
            if _probes.get(loop) is completed:
                del _probes[loop]
            if not completed.cancelled():
                completed.exception()

        task.add_done_callback(retire, context=Context())
    return (await asyncio.shield(task)).copy()


async def observe_environment(
    source: "FileToolMiddleware", browser_requested: bool
) -> tuple[float, dict[str, JsonValue]]:
    mode = source.configuration.execution_mode
    facts: dict[str, JsonValue] = {
        "execution_mode": mode,
        "platform": sys.platform,
        "programs": "container_not_probed",
        "native_isolation": "not_applicable",
        "browser_control": "not_available",
    }
    if mode == "trusted_local":
        facts["programs"] = await _programs()
        facts.update(
            snapshot_network="denied",
            host_loopback="denied",
            scratch_lifetime="one command",
            native_isolation="unavailable",
        )
        try:
            if sys.platform != "win32":
                raise OSError("Fixed-snapshot validation requires Windows native isolation.")
            await probe_workspace_isolation(
                source.files.root if source.files is not None else source.settings.data_dir
            )
        except OSError as error:
            facts["blocker"] = str(error)
        else:
            facts["native_isolation"] = "available"
            if browser_requested:
                from zeekagent.adapters.browser.api import (
                    browser_sdk_capability,
                )

                try:
                    await browser_sdk_capability.probe_browser_sdk(
                        source.settings.data_dir, source.processes.browser_host
                    )
                except (OSError, ValueError) as error:
                    facts["browser_blocker"] = str(error)
                    try:
                        await browser_sdk_capability.probe_browser_sdk(
                            source.settings.data_dir, engine="webkit"
                        )
                    except (OSError, ValueError) as secondary:
                        facts["webkit_blocker"] = str(secondary)
                    else:
                        facts["browser_control"] = "playwright_sdk_webkit_explicit_only"
                else:
                    facts["browser_control"] = "playwright_sdk_electron_chromium_fixed_snapshot"
    ttl = 2 if facts.get("blocker") or facts.get("browser_blocker") else 15
    return monotonic() + ttl, facts


class ExecutionPreflight:
    def __init__(self) -> None:
        self.expires = 0.0
        self.mode = ""
        self.browser_requested = False
        self.facts: dict[str, JsonValue] = {}
        self.preparation: asyncio.Task[tuple[float, dict[str, JsonValue]]] | None = None
        self.preparing_browser = False

    @asynccontextmanager
    async def preparing(self, source: "FileToolMiddleware") -> AsyncIterator[None]:
        """Overlap a service-owned capability observation with independent first-turn work."""
        task = None
        policy = getattr(source.configuration, "harness", None)
        browser = not (policy and policy.sim and policy.enables("dynamic_tools"))
        capabilities = {"run_browser"} if browser else {"run_shell", "run_validation"}
        available = {tool.name for tool in source.tools if tool.name in capabilities}
        if (
            sys.platform == "win32"
            and source.configuration.execution_mode == "trusted_local"
            and available
        ):
            limit = await source.agent_policy.current_limit()
            if limit is None or available.intersection(limit.allowed_tools):
                # Sim can overlap the local command probe without launching any browser runtime.
                self.preparing_browser = browser
                task = asyncio.create_task(observe_environment(source, browser))
                self.preparation = task
        try:
            yield
        finally:
            self.preparation = None
            if task is not None:
                if not task.done():
                    task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    async def apply(
        self, source: "FileToolMiddleware", request: ModelRequest[Any]
    ) -> ModelRequest[Any]:
        source.observer.context_diagnostics = [
            item
            for item in source.observer.context_diagnostics
            if item.code != "execution_environment_preflight"
        ]
        names = {tool.name for tool in request.tools if hasattr(tool, "name")}
        if not names.intersection({"run_shell", "run_validation", "run_browser"}):
            return request
        mode = source.configuration.execution_mode
        browser_requested = "run_browser" in names
        if self.preparation is not None and browser_requested == self.preparing_browser:
            self.expires, self.facts = await self.preparation
            self.preparation = None
            self.mode, self.browser_requested = mode, browser_requested
        if self.expires <= monotonic() or (self.mode, self.browser_requested) != (
            mode,
            browser_requested,
        ):
            self.expires, self.facts = await observe_environment(source, browser_requested)
            self.mode, self.browser_requested = mode, browser_requested
        facts = {
            **self.facts,
            "advertised_command_tools": sorted(
                names & {"run_shell", "run_validation", "run_browser"}
            ),
            "browser_image_understanding": bool(
                source.configuration.model_binding
                and source.configuration.model_binding.profile.vision
            ),
        }
        message = (
            "Execution environment preflight (observed data, not permission): "
            + canonical_json(facts)
            + "\nProgram presence is not proof that its packages, browser profile or workload "
            "can run inside isolation. The browser probe checks a service-owned page through "
            "the paired Electron Chromium page, "
            "including click and assertion; it executes no project code. Reuse "
            "these facts instead of repeated version/discovery commands. Inspect project-local "
            "dependencies only when required. Fixed snapshots deny network and host loopback; "
            "do not invent a browser/DevTools workaround for unavailable capabilities. "
            "When run_browser is available, it serves declared snapshot resources through a "
            "controlled virtual origin without opening host loopback. Text-only models may "
            "inspect DOM and measurements, but cannot claim aesthetic inspection of screenshots. "
            "There is no host fallback. Required unsupported checks remain blocked. "
            "If only explicit WebKit is advertised, specify engine='webkit'; "
            "omitting engine still requests Chromium and will not silently switch. "
            "For a container, host programs say nothing about container availability. "
            "Existing per-command preflight, approvals and scope checks remain authoritative."
        )
        policy = getattr(source.configuration, "harness", None)
        if policy and policy.enables("compact_prompts"):
            if not browser_requested:
                facts.pop("browser_control", None)
                facts.pop("browser_image_understanding", None)
            message = (
                "Execution environment preflight (observed data, not permission): "
                + canonical_json(facts)
                + "\nPresence is not proof of readiness. Snapshots deny network and loopback. "
                "No host fallback. Keep unsupported checks blocked."
                + (
                    " Use the controlled browser origin. Visual checks require image input. "
                    "When only WebKit is available select it explicitly."
                    if browser_requested
                    else ""
                )
            )
        source.observer.context_diagnostics.append(
            Diagnostic(
                code="execution_environment_preflight",
                severity="warning"
                if facts.get("blocker") or facts.get("browser_blocker")
                else "info",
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
                and not (
                    getattr(tool, "name", None) == "run_browser"
                    and (facts.get("blocker") or facts.get("browser_control") == "not_available")
                )
            ],
            system_message=SystemMessage(
                content=blocks,
                additional_kwargs=dict(original.additional_kwargs) if original else {},
            ),
        )
