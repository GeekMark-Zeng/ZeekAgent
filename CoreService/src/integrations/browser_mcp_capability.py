"""Probe a real isolated MCP browser once per observed runtime revision."""

import asyncio
import json
import tempfile
from pathlib import Path

from zeekagent.domain.browser_tools import BrowserCall, BrowserScenario
from zeekagent.integrations.browser_mcp_process import BrowserMcpExecutor
from zeekagent.integrations.browser_mcp_runtime import (
    browser_arguments,
    runtime_directory,
    runtime_fingerprint,
)
from zeekagent.integrations.sandbox_capabilities import cached_capability


async def probe_browser_mcp(data_dir: Path) -> None:
    fingerprint = await asyncio.to_thread(runtime_fingerprint)

    async def probe() -> None:
        parent = data_dir / "browser-probes"
        await asyncio.to_thread(parent.mkdir, parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=parent) as temporary:
            root = Path(temporary)
            await asyncio.to_thread(
                (root / "index.html").write_text,
                "<button onclick=\"this.textContent='ready'\">Start</button>",
                encoding="utf-8",
            )
            scenario = BrowserScenario(
                entry_path="index.html",
                input_paths=["index.html"],
                calls=[
                    BrowserCall(tool="browser_click", arguments={"target": "button"}),
                    BrowserCall(tool="browser_verify_text_visible", arguments={"text": "ready"}),
                ],
            )

            async def sink(stream: str, data: bytes) -> None:
                pass

            result = await BrowserMcpExecutor(root, data_dir).run(
                browser_arguments(scenario.model_dump_json()),
                root,
                sink,
                timeout_seconds=25,
                max_output_bytes=128 * 1024,
            )
            report = json.loads(result.stdout)
            if result.exit_code or report.get("assertions") != 1:
                raise OSError(
                    "The isolated browser MCP probe failed. "
                    + str(report.get("error") or report.get("steps"))[:1200]
                )

    await cached_capability(
        runtime_directory() / "launch.cjs",
        probe,
        success_ttl=300,
        failure_ttl=30,
        context=(fingerprint, str(await asyncio.to_thread(data_dir.resolve))),
    )
