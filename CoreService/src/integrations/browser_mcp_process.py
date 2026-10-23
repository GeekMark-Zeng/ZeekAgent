"""Run official MCP scenarios as ordinary durable snapshot validation processes."""

import asyncio
import base64
import hashlib
import json
import os
import re
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any
from urllib.parse import quote

from langchain_core.messages import ToolMessage

from zeekagent.domain.browser_tools import BrowserScenario
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.schema_validation import schema_validation_message
from zeekagent.integrations.browser_mcp_runtime import (
    ALLOWED_TOOLS,
    ASSERTION_TOOLS,
    ORIGIN,
    runtime_directory,
    runtime_fingerprint,
)
from zeekagent.integrations.file_reads import ReadOnlyFiles
from zeekagent.integrations.image_content import image_media_type
from zeekagent.integrations.mcp_rounds import ManagedMcpClient
from zeekagent.integrations.mcp_session import McpSession
from zeekagent.integrations.native_mcp import NativeMcpChannel, NativeMcpSpec, NativeMcpTransport
from zeekagent.integrations.native_process import OutputSink, ProcessResult, TerminationReason
from zeekagent.integrations.workspace_process import probe_workspace_isolation
from zeekagent.persistence.workspace_git import CaptureControl

Publisher = Callable[[bytes, str, str], Awaitable[dict[str, Any]]]
LINK = re.compile(r"\[[^\]\n]*\]\(([^\)\n]+)\)")


def failed_tool_summary(tool: str, result: ToolMessage) -> str:
    """Retain a concise cause while the complete MCP response stays in the receipt."""
    text = (
        result.content
        if isinstance(result.content, str)
        else "\n".join(
            str(block.get("text", ""))
            for block in result.content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    )
    cause = text.split("Browser logs:", 1)[0].split("Call log:", 1)[0]
    cause = " ".join(line.strip() for line in cause.splitlines() if not line.startswith("###"))
    codes = re.findall(r"exitCode=(-?\d+)", text)
    if codes:
        # An exit code identifies the failed process, not the cause of its assertion.
        cause += f" Browser exit code: 0x{int(codes[-1]) & 0xFFFFFFFF:08X}."
    return f"{tool} failed: {cause or 'The MCP tool reported an error.'}"[:1600]


async def project_result(
    result: ToolMessage,
    root: Path,
    scratch: Path,
    publish: Publisher | None,
    *,
    name: str,
) -> dict[str, Any]:
    text = (
        result.content
        if isinstance(result.content, str)
        else "\n".join(
            str(block.get("text", ""))
            for block in result.content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    )
    artifacts = []
    snapshots = []
    image_digests: set[str] = set()
    files = await asyncio.to_thread(
        ReadOnlyFiles, scratch / "browser-output", max_file_bytes=16 * 1024 * 1024
    )
    for reference in dict.fromkeys(LINK.findall(text)):
        target = Path(reference)
        target = target if target.is_absolute() else root / target
        # Only the terminated worker's own output directory is importable. Page text is untrusted.
        try:
            absolute = await asyncio.to_thread(os.path.abspath, target)
            relative = Path(absolute).relative_to(files.root).as_posix()
        except ValueError:
            continue
        try:
            data = await asyncio.to_thread(files.bytes, relative, CaptureControl(5))
        except (OSError, ValueError, ServiceError):
            continue
        media = (
            "image/png"
            if data.startswith(b"\x89PNG\r\n\x1a\n")
            else "image/jpeg"
            if data.startswith(b"\xff\xd8\xff")
            else None
        )
        if media and publish:
            image_digests.add(hashlib.sha256(data).hexdigest())
            screenshot_artifact = await publish(data, media, target.name)
            artifacts.append(screenshot_artifact)
            text = text.replace(reference, screenshot_artifact["artifact_id"])
            continue
        if target.suffix.lower() in {".yml", ".yaml", ".txt", ".log", ".json"}:
            decoded = data.decode("utf-8", "replace")
            artifact = await publish(data, "text/plain", target.name) if publish else None
            if artifact:
                artifacts.append(artifact)
            preview = (
                decoded
                if len(decoded) <= 16000
                else decoded[:12000] + "\n[Full text retained in artifact.]"
            )
            text = text.replace(reference, artifact["artifact_id"] if artifact else target.name)
            if target.suffix.lower() in {".yml", ".yaml"} and artifact:
                snapshots.append(
                    {
                        "artifact_id": artifact["artifact_id"],
                        "text": preview,
                        "complete": len(decoded) <= 16000,
                    }
                )
            else:
                text += "\n" + preview
    for index, block in enumerate(result.content if isinstance(result.content, list) else []):
        if not isinstance(block, dict) or block.get("type") not in {"image_url", "image"}:
            continue
        media = image_media_type(block)
        encoded = block.get("base64")
        if not isinstance(encoded, str):
            url = block.get("image_url", {})
            url = url.get("url", "") if isinstance(url, dict) else url
            encoded = (
                url.split(";base64,", 1)[1] if isinstance(url, str) and ";base64," in url else None
            )
        if media not in {"image/png", "image/jpeg", "image/webp"} or not isinstance(encoded, str):
            continue
        data = base64.b64decode(encoded, validate=True)
        if len(data) > 16 * 1024 * 1024:
            raise ValueError("Browser image exceeds the artifact byte boundary.")
        digest = hashlib.sha256(data).hexdigest()
        if publish and digest not in image_digests:
            image_digests.add(digest)
            artifacts.append(await publish(data, media, f"{name}-{index}.png"))
    return {
        "status": result.status,
        "text": text,
        "artifacts": list({item["artifact_id"]: item for item in artifacts}.values()),
        **({"snapshots": snapshots} if snapshots else {}),
    }


class BrowserMcpExecutor:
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
        await asyncio.to_thread(runtime_fingerprint)
        scenario = BrowserScenario.model_validate_json(argv[-1])
        if any(call.tool not in ALLOWED_TOOLS for call in scenario.calls):
            raise ValueError("This MCP browser tool is outside the admitted offline capabilities.")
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
        runtime = runtime_directory()
        records: list[tuple[str, str, ToolMessage]] = []
        projected: list[dict[str, Any]] = []
        schemas: dict[str, Any] = {}

        async def collect(scratch: Path) -> None:
            for index, (tool, requirement, result) in enumerate(records):
                projected.append(
                    {
                        "tool": tool,
                        "requirement": requirement,
                        **await project_result(
                            result, self.root, scratch, self.publish, name=f"browser-{index}"
                        ),
                    }
                )

        channel = NativeMcpChannel(
            NativeMcpSpec(
                self.root,
                self.data_dir,
                (argv[0], str(runtime / "launch.cjs"), str(runtime), str(self.root)),
                (runtime,),
                self.denied_paths,
            ),
            collect=collect,
        )

        async def authorize() -> None:
            if stop is not None and stop.is_set():
                raise asyncio.CancelledError()

        actor = McpSession(ManagedMcpClient(NativeMcpTransport(channel, authorize), timeout=20))
        reason: TerminationReason = "completed"
        error = ""

        async def execute() -> None:
            nonlocal reason, error
            await actor.start()
            common = {
                "browser_navigate",
                "browser_click",
                "browser_evaluate",
                "browser_take_screenshot",
                "browser_resize",
                "browser_press_key",
                "browser_fill_form",
                *ASSERTION_TOOLS,
            }
            selected = common if not scenario.calls else {call.tool for call in scenario.calls}
            catalog = {item["name"]: item["input_schema"] for item in actor.catalog()}
            schemas.update({name: schema for name, schema in catalog.items() if name in selected})
            if started is not None:
                await started(channel.pid)
            # Validate the whole batch before navigating or changing private page state.
            for index, call in enumerate(scenario.calls):
                schema = catalog.get(call.tool)
                if schema is None:
                    raise ValueError(
                        f"calls[{index}]: {call.tool} is absent from this MCP catalog."
                    )
                problem = schema_validation_message(
                    schema, call.arguments, path=f"calls[{index}].arguments"
                )
                if problem:
                    raise ValueError(problem)
            calls = [
                (
                    "browser_navigate",
                    {"url": ORIGIN + "/" + quote(scenario.entry_path, safe="/")},
                    "Open fixed page",
                )
            ]
            calls.extend((call.tool, call.arguments, call.requirement) for call in scenario.calls)
            for index, (tool, arguments, requirement) in enumerate(calls):
                await authorize()
                if tool != "browser_navigate" and tool not in ALLOWED_TOOLS:
                    raise ValueError("The requested MCP tool is outside the browser capability.")
                if "filename" in arguments:
                    if channel.scratch is None:
                        raise RuntimeError("The browser output boundary is not available.")
                    arguments = {
                        **arguments,
                        "filename": str(
                            channel.scratch
                            / "browser-output"
                            / f"step-{index}-{arguments['filename']}"
                        ),
                    }
                result = await actor.invoke(tool, arguments, f"browser-step-{index}")
                records.append((tool, requirement, result))
                await sink("stderr", f"Browser step {index + 1}: {tool} {result.status}\n".encode())
                if result.status == "error":
                    reason, error = "error", failed_tool_summary(tool, result)
                    return

        try:
            async with asyncio.timeout(timeout_seconds):
                await execute()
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
            from zeekagent.runtime.cleanup import complete_cleanup

            await complete_cleanup(actor.close())
        if reason == "error" and channel.stderr_tail:
            diagnostic = channel.stderr_tail.decode("utf-8", "replace").strip()
            error = error[:900] + "\nNative MCP stderr (diagnostic data):\n" + diagnostic[-1000:]
        passed = (
            reason == "completed"
            and bool(records)
            and all(r.status == "success" for _, _, r in records)
        )
        report = {
            "backend": "playwright_mcp",
            "engine": "webkit",
            "error": error,
            "completed_calls": len(records),
            "assertions": sum(
                tool in ASSERTION_TOOLS and r.status == "success" for tool, _, r in records
            ),
            "steps": projected,
            **({"tool_schemas": schemas} if not scenario.calls or not passed else {}),
        }
        output = json.dumps(report, ensure_ascii=True).encode()
        if len(output) > max_output_bytes:
            output = json.dumps(
                {
                    "backend": "playwright_mcp",
                    "error": "The browser result exceeded its byte limit; narrow observations.",
                    "assertions": 0,
                }
            ).encode()
            passed, reason = False, "error"
        await sink("stdout", output)
        return ProcessResult(0 if passed else 1, reason, output, error.encode())
