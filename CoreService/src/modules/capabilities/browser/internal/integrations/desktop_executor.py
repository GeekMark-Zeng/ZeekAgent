"""Execute one paired desktop scenario through the existing durable process journal."""

import asyncio
import base64
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from zeekagent.domain.browser_tools import ASSERTION_TOOLS, BrowserScenario
from zeekagent.modules.capabilities.browser.internal.integrations.desktop_host import (
    DesktopBrowserHost,
)
from zeekagent.modules.capabilities.processes.api.native_process import (
    ProcessResult,
    TerminationReason,
)


class DesktopBrowserExecutor:
    def __init__(
        self,
        root: Path,
        host: DesktopBrowserHost,
        owner: Callable[[], dict[str, Any]],
        publish: Any,
    ):
        self.root, self.host, self.owner, self.publish = root, host, owner, publish

    async def preflight(self, argv: list[str], cwd: Path, *, timeout_seconds: float) -> None:
        if cwd != self.root or timeout_seconds <= 0:
            raise ValueError("Browser execution requires its immutable input root.")
        self.host.available()

    async def run(
        self,
        argv: list[str],
        cwd: Path,
        sink: Any,
        *,
        timeout_seconds: float,
        max_output_bytes: int,
        stop: asyncio.Event | None = None,
        started: Any = None,
    ) -> ProcessResult:
        await self.preflight(argv, cwd, timeout_seconds=timeout_seconds)
        scenario = BrowserScenario.model_validate_json(argv[-1])
        job = self.host.submit(self.root, scenario.model_dump(mode="json"), self.owner())
        steps: list[dict[str, Any]] = []
        artifacts: dict[str, dict[str, Any]] = {}
        reason: TerminationReason = "completed"
        error = ""
        security: dict[str, Any] = {}
        buffers: dict[str, bytearray] = {}
        expected_index, pending = 0, False
        if started:
            # ProcessService records logical execution start; this is not a browser PID claim.
            await started(0)
        try:
            async with asyncio.timeout(timeout_seconds):
                while True:
                    if stop is not None and stop.is_set():
                        raise OSError(
                            "Browser cancelled before confirmed completion; "
                            "reconcile the retained progress."
                        )
                    try:
                        item = await asyncio.wait_for(job.reports.get(), 0.1)
                    except TimeoutError:
                        if job.epoch != self.host.epoch:
                            raise OSError(
                                "Browser host disconnected; "
                                "in-flight effects require reconciliation."
                            ) from None
                        continue
                    if item is None:
                        raise OSError(
                            "Browser host disconnected; in-flight effects require reconciliation."
                        )
                    report, reply = item
                    kind, data = report["kind"], report["payload"]
                    if not isinstance(data, dict):
                        raise ValueError("Browser report payload must be an object.")
                    if kind == "ready":
                        if security or expected_index or pending:
                            raise ValueError("Browser readiness must precede every page action.")
                        security = data.get("security", {})
                        if not all(
                            security.get(key) is True
                            for key in (
                                "renderer_sandbox",
                                "node_integration_disabled",
                                "isolated_session",
                            )
                        ):
                            raise ValueError(
                                "The real browser page does not meet its admitted security profile."
                            )
                    elif kind == "artifact":
                        if not pending:
                            raise ValueError("Browser evidence requires an admitted step.")
                        name, encoded = data["name"], data["data"]
                        if Path(name).name != name or any(c in name for c in "/\\:"):
                            raise ValueError("Invalid private browser artifact name.")
                        raw = base64.b64decode(encoded, validate=True)
                        current = buffers.setdefault(name, bytearray())
                        if data.get("offset", 0) != len(current):
                            raise ValueError("Browser artifact chunks are out of order.")
                        current.extend(raw)
                        if len(current) > 16 * 1024 * 1024 or len(buffers) > 16:
                            raise ValueError("Browser artifact exceeds its byte boundary.")
                        if not data.get("final", True):
                            reply.set_result({"continue": True})
                            continue
                        raw = bytes(buffers.pop(name))
                        if hashlib.sha256(raw).hexdigest() != data["digest"]:
                            raise ValueError("Browser artifact bytes or digest do not match.")
                        artifact = await self.publish(raw, data["media_type"], name)
                        artifacts[name] = {
                            **artifact,
                            "text": raw.decode("utf-8") if data["kind"] == "snapshot" else None,
                        }
                    elif kind == "intent":
                        if (
                            not security
                            or pending
                            or data.get("index") != expected_index
                            or expected_index > len(scenario.calls)
                            or (steps and steps[-1]["status"] == "error")
                        ):
                            raise ValueError("Browser step intent is out of order.")
                        call = (
                            {"tool": "browser_navigate"}
                            if expected_index == 0
                            else scenario.calls[expected_index - 1].model_dump()
                        )
                        if data.get("tool") != call["tool"]:
                            raise ValueError("Browser step does not match its frozen scenario.")
                        pending = True
                    elif kind == "step":
                        if not pending or data.get("index") != expected_index:
                            raise ValueError("Browser step result has no matching intent.")
                        step = dict(data["step"])
                        expected_tool = (
                            "browser_navigate"
                            if expected_index == 0
                            else scenario.calls[expected_index - 1].tool
                        )
                        if step.get("tool") != expected_tool or step.get("status") not in {
                            "success",
                            "error",
                        }:
                            raise ValueError("Browser result does not match its admitted step.")
                        snapshots, refs = [], []
                        for file in step.pop("files", []):
                            saved = artifacts.get(file["filename"])
                            if saved is None:
                                raise ValueError(
                                    "Browser evidence was not imported before its step."
                                )
                            refs.append({k: v for k, v in saved.items() if k != "text"})
                            if file["kind"] == "snapshot":
                                snapshots.append(
                                    {
                                        "artifact_id": saved["artifact_id"],
                                        "text": saved["text"],
                                        "complete": True,
                                    }
                                )
                        step.update(artifacts=refs, snapshots=snapshots)
                        steps.append(step)
                        expected_index += 1
                        pending = False
                    elif kind == "done":
                        if (
                            pending
                            or buffers
                            or not steps
                            or (
                                steps[-1]["status"] == "success"
                                and expected_index != len(scenario.calls) + 1
                            )
                        ):
                            raise ValueError("Browser execution ended before its declared steps.")
                    elif kind == "fatal":
                        raise OSError(str(data.get("error", "Browser host failed."))[:2000])
                    else:
                        raise ValueError("Unsupported browser execution report.")
                    # Commit the journal before granting another action.
                    await sink(
                        "stderr",
                        (
                            json.dumps(
                                {
                                    "browser_checkpoint": report["sequence"],
                                    "kind": kind,
                                    "index": data.get("index"),
                                    **({"step": steps[-1]} if kind == "step" else {}),
                                }
                            )
                            + "\n"
                        ).encode(),
                    )
                    if not reply.done():
                        reply.set_result({"continue": stop is None or not stop.is_set()})
                    if kind == "done":
                        break
        except TimeoutError as failure:
            raise OSError(
                "Browser deadline exceeded; reconcile retained progress before retrying."
            ) from failure
        finally:
            self.host.close(job)
        passed = not error and bool(steps) and all(s["status"] == "success" for s in steps)
        report = {
            "backend": "playwright_sdk",
            "engine": "chromium",
            "runtime": "electron",
            "version": self.host.capability.get("chromium"),
            "error": error,
            "security_profile": "electron_sandboxed_snapshot_v1",
            "security": {**security, "outer_appcontainer": False},
            "context_lifecycle": {
                "before_entry": "fresh_browser_with_empty_storage",
                "within_scenario": "reload_retains_storage",
                "between_calls": "no_page_or_storage_carryover",
            },
            "assertions": sum(
                s["tool"] in ASSERTION_TOOLS and s["status"] == "success" for s in steps
            ),
            "completed_calls": len(steps),
            "steps": steps,
            "logs": [],
        }
        output = json.dumps(report).encode()
        if len(output) > max_output_bytes:
            raise OSError(
                "Browser report exceeded its existing output boundary; evidence remains saved."
            )
        await sink("stdout", output)
        return ProcessResult(0 if passed else 1, reason, output, error.encode())
