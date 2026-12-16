"""Execute one paired desktop scenario through the existing durable process journal."""

import asyncio
import base64
import hashlib
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

from zeekagent.domain.browser_tools import ASSERTION_TOOLS, BrowserScenario
from zeekagent.domain.browser_touch import observed_tap
from zeekagent.modules.capabilities.browser.internal.integrations.desktop_host import (
    DesktopBrowserHost,
)
from zeekagent.modules.capabilities.browser.internal.integrations.mounted_application import (
    MountedApplication,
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
        application: MountedApplication | None = None,
    ):
        self.root, self.host, self.owner, self.publish = root, host, owner, publish
        self.application = application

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
        if bool(scenario.service) != bool(self.application):
            raise PermissionError("The browser service has no verified execution binding.")
        job = self.host.submit(
            self.root, scenario.model_dump(mode="json"), self.owner(), self.application
        )
        steps: list[dict[str, Any]] = []
        artifacts: dict[str, dict[str, Any]] = {}
        reason: TerminationReason = "completed"
        error = ""
        security: dict[str, Any] = {}
        buffers: dict[str, bytearray] = {}
        logs: list[dict[str, Any]] = []
        expected_index, pending = 0, False
        manual = False
        preparing_failed = False
        opening_application = False
        stop_watcher = asyncio.create_task(job.wake_on_stop(stop)) if stop is not None else None

        def require_current_execution(interrupted: bool = False) -> None:
            if stop is not None and stop.is_set():
                raise OSError(
                    "Browser cancelled before confirmed completion; "
                    "reconcile the retained progress."
                )
            if interrupted or job.closed or job.epoch != self.host.epoch:
                raise OSError(
                    "Browser host disconnected; in-flight effects require reconciliation."
                )

        try:
            if started:
                # ProcessService records logical execution start; this is not a browser PID claim.
                await started(0)
            async with asyncio.timeout(timeout_seconds):
                while True:
                    item = await job.next_report()
                    require_current_execution(interrupted=item is None)
                    report, reply = item
                    kind, data = report["kind"], report["payload"]
                    assertion_error = None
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
                        if self.application:
                            opening_application = True
                            await self.application.open(
                                scenario, check_execution=require_current_execution
                            )
                    elif kind == "artifact":
                        is_log = data.get("kind") == "log" and data.get("name") in {
                            "console-messages.jsonl",
                            "network-requests.jsonl",
                        }
                        if not pending and not (is_log and steps):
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
                        artifact = (
                            await self.publish(raw, data["media_type"], name)
                            if self.publish
                            else None
                        )
                        text = raw.decode("utf-8") if data["kind"] == "snapshot" else None
                        artifacts[name] = {
                            **(artifact or {}),
                            "text": text
                            if text is None or len(text) <= 16000
                            else text[:12000] + "\n[Full text retained in artifact.]",
                            "complete": text is None or len(text) <= 16000,
                        }
                        if is_log and artifact:
                            logs.append(artifact)
                    elif kind == "intent":
                        if (
                            manual
                            or not security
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
                        if self.application:
                            self.application.step = expected_index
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
                            if saved.get("artifact_id"):
                                refs.append(
                                    {
                                        k: v
                                        for k, v in saved.items()
                                        if k not in {"text", "complete"}
                                    }
                                )
                            if file["kind"] == "snapshot" and saved.get("artifact_id"):
                                snapshots.append(
                                    {
                                        "artifact_id": saved["artifact_id"],
                                        "text": saved["text"],
                                        "complete": saved["complete"],
                                    }
                                )
                        step.update(artifacts=refs, snapshots=snapshots)
                        if (
                            expected_tool == "browser_tap"
                            and step["status"] == "success"
                            and not observed_tap(
                                scenario.calls, expected_index - 1, step.get("touch")
                            )
                        ):
                            assertion_error = (
                                "Missing or mismatched native touch evidence for the requested "
                                "target, step and viewport."
                            )
                            step.update(status="error", text=assertion_error)
                        steps.append(step)
                        if self.application:
                            application_error = self.application.observe_step(
                                scenario, expected_index, step["status"]
                            )
                            assertion_error = assertion_error or application_error
                            if assertion_error:
                                step.update(status="error", text=assertion_error)
                        expected_index += 1
                        pending = False
                    elif kind == "takeover":
                        if manual or pending or not steps:
                            raise ValueError(
                                "Manual inspection requires a confirmed step boundary."
                            )
                        manual = True
                        if self.application:
                            self.application.active = False
                    elif kind == "intervened":
                        if not manual or pending:
                            raise ValueError("This page was not released for manual inspection.")
                        reason, error = (
                            "error",
                            (
                                "Manual inspection changed the verification boundary. "
                                "Prior observations are retained, "
                                "but fresh automatic verification is required."
                            ),
                        )
                    elif kind == "done":
                        if (
                            manual
                            or pending
                            or buffers
                            or (self.application and self.application.in_flight)
                            or not steps
                            or (
                                steps[-1]["status"] == "success"
                                and expected_index != len(scenario.calls) + 1
                            )
                        ):
                            raise ValueError("Browser execution ended before its declared steps.")
                    elif kind == "fatal":
                        error = str(data.get("error", "Browser host failed."))[:2000]
                        # A paired first report can settle preparation only before this broker
                        # has admitted any action or started an adopted workspace application.
                        if (
                            data.get("phase") != "preparation"
                            or report["sequence"] != 1
                            or security
                        ):
                            raise OSError(error)
                        preparing_failed = True
                        reason = "error"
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
                                    **({"phase": "preparation"} if preparing_failed else {}),
                                    **({"step": steps[-1]} if kind == "step" else {}),
                                }
                            )
                            + "\n"
                        ).encode(),
                    )
                    # A stop or disconnect can arrive during the durable write.
                    require_current_execution()
                    if not reply.done():
                        reply.set_result(
                            {
                                "continue": True,
                                **({"assertion_error": assertion_error} if assertion_error else {}),
                                **({"artifact": artifact} if kind == "artifact" else {}),
                            }
                        )
                    if kind in {"done", "intervened"} or preparing_failed:
                        break
        except TimeoutError as failure:
            raise OSError(
                "Browser deadline exceeded; reconcile retained progress before retrying."
            ) from failure
        finally:
            if stop_watcher:
                stop_watcher.cancel()
            self.host.close(job)
            try:
                if opening_application and self.application:
                    await self.application.close()
            finally:
                if stop_watcher:
                    await asyncio.gather(stop_watcher, return_exceptions=True)
        passed = not error and bool(steps) and all(s["status"] == "success" for s in steps)
        if not passed and steps and not error:
            failed = next(step for step in steps if step["status"] == "error")
            reason = "error"
            error = f"{failed['tool']} failed: {failed.get('text', '')}"[:2000]
        report = {
            "backend": "playwright_sdk",
            "engine": "chromium",
            "runtime": "electron",
            "host": job.host_capability,
            "version": job.host_capability["chromium"],
            "error": error,
            "assertions": sum(
                s["tool"] in ASSERTION_TOOLS and s["status"] == "success" for s in steps
            ),
            "completed_calls": len(steps),
            "steps": steps,
            "logs": logs,
        }
        if preparing_failed:
            report["failure_phase"] = "preparation"
        else:
            report.update(
                security_profile="electron_sandboxed_snapshot_v1",
                security={**security, "outer_appcontainer": False, "manual_intervention": manual},
                context_lifecycle={
                    "before_entry": "fresh_browser_with_empty_storage",
                    "within_scenario": "reload_retains_storage",
                    "between_calls": "no_page_or_storage_carryover",
                },
            )
        if opening_application and self.application:
            report["snapshot_application"] = {
                **self.application.receipt(),
                "exchanges": self.application.exchanges,
            }
        output = json.dumps(report).encode()
        if len(output) > max_output_bytes:
            raise OSError(
                "Browser report exceeded its existing output boundary; evidence remains saved."
            )
        await sink("stdout", output)
        return ProcessResult(0 if passed else 1, reason, output, error.encode())
