"""Probe a real isolated SDK browser once per observed runtime revision."""

import asyncio
import json
import tempfile
from pathlib import Path
from typing import Literal

from zeekagent.domain.browser_tools import BrowserCall, BrowserScenario
from zeekagent.modules.capabilities.browser.internal.integrations.browser_sdk_process import (
    BrowserSdkExecutor,
)
from zeekagent.modules.capabilities.browser.internal.integrations.browser_sdk_runtime import (
    browser_arguments,
    runtime_directory,
    runtime_fingerprint,
)
from zeekagent.modules.capabilities.browser.internal.integrations.desktop_executor import (
    DesktopBrowserExecutor,
)
from zeekagent.modules.capabilities.browser.internal.integrations.desktop_host import (
    DesktopBrowserHost,
)
from zeekagent.modules.capabilities.processes.api.sandbox_capabilities import cached_capability


async def probe_browser_sdk(
    data_dir: Path,
    host: DesktopBrowserHost | None = None,
    *,
    engine: Literal["chromium", "webkit"] = "chromium",
) -> None:
    if host is None and engine == "chromium":
        raise OSError(
            "The paired Electron Chromium host is unavailable; no host fallback is admitted."
        )
    fingerprint = (
        host.available()
        if host is not None and engine == "chromium"
        else await asyncio.to_thread(runtime_fingerprint, "webkit")
    )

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
                engine=engine,
                entry_path="index.html",
                input_paths=["index.html"],
                calls=[
                    BrowserCall(tool="browser_click", arguments={"target": "button"}),
                    BrowserCall(tool="browser_verify_text_visible", arguments={"text": "ready"}),
                ],
            )

            async def sink(stream: str, data: bytes) -> None:
                pass

            executor = (
                DesktopBrowserExecutor(
                    root,
                    host,
                    lambda: {"operation_id": "capability-probe", "session_id": "", "run_id": ""},
                    None,
                )
                if host is not None and engine == "chromium"
                else BrowserSdkExecutor(root, data_dir)
            )
            result = await executor.run(
                browser_arguments(scenario.model_dump_json()),
                root,
                sink,
                timeout_seconds=25,
                max_output_bytes=128 * 1024,
            )
            report = json.loads(result.stdout)
            if result.exit_code or report.get("assertions") != 1:
                raise OSError(
                    "The paired Chromium browser probe failed. "
                    + str(report.get("error") or report.get("steps"))[:1200]
                )

    await cached_capability(
        runtime_directory() / "launch.cjs",
        probe,
        success_ttl=300,
        failure_ttl=30,
        context=(fingerprint, str(await asyncio.to_thread(data_dir.resolve))),
    )
