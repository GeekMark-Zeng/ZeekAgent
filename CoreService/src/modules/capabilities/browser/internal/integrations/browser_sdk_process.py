"""Execute an SDK batch within immutable inputs and existing durable process ownership."""

import asyncio
import json
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from zeekagent.domain.browser_tools import ASSERTION_TOOLS, BrowserScenario
from zeekagent.domain.schema_validation import schema_validation_message
from zeekagent.modules.capabilities.browser.internal.integrations.browser_sdk_runtime import (
    runtime_directory,
    runtime_fingerprint,
    webview_runtime,
)
from zeekagent.modules.capabilities.browser.internal.integrations.browser_security import (
    audit_browser_processes,
)
from zeekagent.modules.capabilities.files.api.file_reads import ReadOnlyFiles
from zeekagent.modules.capabilities.files.api.workspace_git import CaptureControl
from zeekagent.modules.capabilities.processes.api.native_process import (
    OutputSink,
    ProcessResult,
    TerminationReason,
)
from zeekagent.modules.capabilities.processes.api.native_stdio import (
    NativeStdioChannel,
    NativeStdioSpec,
)
from zeekagent.modules.capabilities.processes.api.workspace_process import probe_workspace_isolation
from zeekagent.modules.contracts.api.threads import joined_thread

Publisher = Callable[[bytes, str, str], Awaitable[dict[str, Any]]]


class BrowserSdkExecutor:
    def __init__(
        self,
        root: Path,
        data_dir: Path,
        *,
        read_only: bool = True,
        denied_paths: tuple[Path, ...] = (),
        publish: Publisher | None = None,
    ):
        if not read_only:
            raise ValueError("Browser scenarios require a read-only snapshot.")
        self.root, self.data_dir, self.denied_paths = root, data_dir, denied_paths
        self.publish = publish

    async def preflight(self, argv: list[str], cwd: Path, *, timeout_seconds: float) -> None:
        if cwd != self.root or timeout_seconds <= 0:
            raise ValueError("Browser validation must remain inside its fixed snapshot.")
        scenario = BrowserScenario.model_validate_json(argv[-1])
        await asyncio.to_thread(runtime_fingerprint, scenario.engine)
        await probe_workspace_isolation(cwd)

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
        scenario = BrowserScenario.model_validate_json(argv[-1])
        if cwd != self.root or timeout_seconds <= 0 or max_output_bytes < 1:
            raise ValueError("The browser needs a fixed snapshot and positive execution limits.")
        runtime = runtime_directory()
        schemas = json.loads(await asyncio.to_thread((runtime / "schemas.json").read_text))
        records: list[dict[str, Any]] = []
        projected: list[dict[str, Any]] = []
        logs: list[dict[str, Any]] = []
        security: dict[str, bool] = {}
        version, error = "", ""
        reason: TerminationReason = "completed"

        async def collect(scratch: Path) -> None:
            if not records:
                return
            files = await asyncio.to_thread(
                ReadOnlyFiles, scratch / "browser-output", max_file_bytes=16 * 1024 * 1024
            )
            for record in records:
                step = {key: value for key, value in record.items() if key != "files"}
                step.update(artifacts=[], snapshots=[])
                for item in record.get("files", []):
                    name = item["filename"]
                    if Path(name).name != name or "/" in name or "\\" in name:
                        raise ValueError("The browser output escaped its private file boundary.")
                    data = await asyncio.to_thread(files.bytes, name, CaptureControl(5))
                    artifact = (
                        await self.publish(data, item["media_type"], item.get("label", name))
                        if self.publish
                        else None
                    )
                    if artifact:
                        step["artifacts"].append(artifact)
                    if item["kind"] == "snapshot" and artifact:
                        text = data.decode("utf-8")
                        step["snapshots"].append(
                            {
                                "artifact_id": artifact["artifact_id"],
                                "text": text
                                if len(text) <= 16000
                                else text[:12000] + "\n[Full text retained in artifact.]",
                                "complete": len(text) <= 16000,
                            }
                        )
                projected.append(step)
            if self.publish:
                for name in ("console-messages.jsonl", "network-requests.jsonl"):
                    try:
                        data = await asyncio.to_thread(files.bytes, name, CaptureControl(5))
                    except FileNotFoundError:
                        continue
                    if data:
                        logs.append(await self.publish(data, "text/plain", name))

        selected_runtime = (
            await asyncio.to_thread(webview_runtime) if scenario.engine == "webview2" else None
        )
        channel = NativeStdioChannel(
            NativeStdioSpec(
                self.root,
                self.data_dir,
                (argv[0], str(runtime / "launch.cjs"), str(self.root), str(selected_runtime or "")),
                (runtime, *((selected_runtime,) if selected_runtime else ())),
                self.denied_paths,
                "browser-sandboxes",
            ),
            collect=collect,
        )

        async def execute() -> None:
            nonlocal version, error, reason
            # Reject every invalid call before starting a browser or mutating private page state.
            for index, call in enumerate(scenario.calls):
                problem = schema_validation_message(
                    schemas[call.tool], call.arguments, path=f"calls[{index}].arguments"
                )
                if problem:
                    raise ValueError(problem)
            await channel.open()
            if started:
                await started(channel.pid)
            await joined_thread(channel.write, scenario.model_dump_json().encode() + b"\n")
            pending = bytearray()
            stderr_bytes = 0
            while True:
                frame = await joined_thread(channel.read_frame)
                if frame is None:
                    raise OSError("The browser worker exited without a final receipt.")
                kind, data = frame
                if kind == 2:
                    stderr_bytes += len(data)
                    if stderr_bytes > channel.max_bytes:
                        raise OSError("Browser stderr exceeds its byte boundary.")
                    continue
                pending.extend(data)
                if len(pending) > channel.max_bytes:
                    raise OSError("Browser output exceeds its frame boundary.")
                while b"\n" in pending:
                    line, _, rest = pending.partition(b"\n")
                    pending = bytearray(rest)
                    value = json.loads(line)
                    if value["type"] == "fatal":
                        raise OSError(value["error"])
                    if value["type"] == "done":
                        return
                    if value["type"] not in {"ready", "step"}:
                        raise OSError("The browser worker returned an unknown frame.")
                    if value["type"] == "step":
                        record = value["step"]
                        records.append(record)
                        await sink(
                            "stderr",
                            (
                                f"Browser step {len(records)}: "
                                f"{record['tool']} {record['status']}\n"
                            ).encode(),
                        )
                        if record["status"] == "error":
                            reason, error = (
                                "error",
                                (
                                    f"Step {len(records) - 1}: {record['tool']} failed "
                                    f"({record.get('requirement') or 'unlabelled check'}): "
                                    f"{record['text']}"
                                )[:1600],
                            )
                            if isinstance(record.get("document_focus"), dict):
                                error += " Document focus at failure: " + json.dumps(
                                    record["document_focus"], ensure_ascii=True
                                )[:800]
                            if record["tool"] == "browser_verify_expression":
                                error += (
                                    " Inspect existing step observations before repeating the "
                                    "scenario. Check actual matched counts and visible geometry; "
                                    "hidden elements are not visible layout failures. Distinguish "
                                    "a faulty harness from a product defect. "
                                    "Do not weaken required outcomes or mark this failed assertion "
                                    "passed."
                                )
                    else:
                        version = value["version"]
                    if stop is not None and stop.is_set():
                        raise asyncio.CancelledError()
                    if scenario.engine == "webview2":
                        security.update(
                            await asyncio.to_thread(audit_browser_processes, channel, value)
                        )
                    await joined_thread(channel.write, b"continue\n")

        worker = asyncio.create_task(execute())
        stopped = asyncio.create_task(stop.wait()) if stop is not None else None
        try:
            async with asyncio.timeout(timeout_seconds):
                if stopped:
                    done, _ = await asyncio.wait(
                        {worker, stopped}, return_when=asyncio.FIRST_COMPLETED
                    )
                    if worker not in done:
                        raise asyncio.CancelledError()
                await worker
        except TimeoutError:
            reason, error = (
                "timeout",
                "Browser call timed out; completed observations are retained.",
            )
        except asyncio.CancelledError:
            reason, error = "cancelled", "Browser call cancelled at its owned process boundary."
            if stop is None or not stop.is_set():
                raise
        except Exception as failure:
            reason, error = "error", str(failure)[:2000]
        finally:
            from zeekagent.modules.contracts.api.cleanup import complete_cleanup

            try:
                await complete_cleanup(channel.close())
            except Exception as failure:
                reason, error = (
                    "error",
                    "Browser evidence collection failed: " + str(failure)[:1600],
                )
            finally:
                worker.cancel()
                if stopped:
                    stopped.cancel()
                await asyncio.gather(
                    worker, *([stopped] if stopped else []), return_exceptions=True
                )
        if reason == "error" and channel.stderr_tail:
            error = (
                error[:900]
                + "\nNative browser stderr (diagnostic data):\n"
                + channel.stderr_tail.decode("utf-8", "replace")[-1000:]
            )
        passed = (
            reason == "completed"
            and bool(records)
            and all(record["status"] == "success" for record in records)
        )
        report = {
            "backend": "playwright_sdk",
            "engine": scenario.engine,
            "context_lifecycle": {
                "before_entry": "fresh_browser_with_empty_storage",
                "within_scenario": "reload_retains_storage",
                "between_calls": "no_page_or_storage_carryover",
            },
            "version": version,
            "error": error,
            "completed_calls": len(records),
            "assertions": sum(
                record["tool"] in ASSERTION_TOOLS and record["status"] == "success"
                for record in records
            ),
            "steps": projected,
            "logs": logs,
            "security": security,
            **(
                {
                    "tool_schemas": {
                        name: schemas[name]
                        for name in (
                            sorted({call.tool for call in scenario.calls})
                            if scenario.calls
                            else schemas
                        )
                    }
                }
                if not scenario.calls or not records
                else {}
            ),
        }
        output = json.dumps(report, ensure_ascii=True).encode()
        if len(output) > max_output_bytes:
            output = json.dumps(
                {
                    "backend": "playwright_sdk",
                    "engine": scenario.engine,
                    "error": "The browser result exceeds its byte boundary; narrow observations.",
                    "assertions": 0,
                }
            ).encode()
            passed, reason = False, "error"
        await sink("stdout", output)
        return ProcessResult(0 if passed else 1, reason, output, error.encode())
