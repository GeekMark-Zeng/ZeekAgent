"""Retain the old browser receipt and published image through real service APIs."""

import asyncio
import json
import sys
from pathlib import Path
from unittest.mock import AsyncMock, patch

from tests.api.test_artifacts import PNG
from tests.api.test_hyperagent_dispatch import (
    ROOT,
    allow_dispatch,
    dispatch_service,
    key,
    register,
    task_rows,
    wait_status,
)
from tests.compatibility.rust_history.current26 import stopped_copy
from tests.integration.test_models import chat_stream
from tests.runtime.test_file_tools import tool_stream
from zeekagent.adapters.engines.langgraph.agent.internal.planning import execution_preflight
from zeekagent.adapters.engines.langgraph.agent.internal.tools import browser_tools
from zeekagent.adapters.processes.internal.integrations.native_process import ProcessResult
from zeekagent.adapters.storage.internal.application.export_capture import capture_export
from zeekagent.domain.exports import ExportOptions, ExportSettings

SCREENSHOT = {
    "engine": "webkit",
    "entry_path": "index.html",
    "input_paths": ["index.html"],
    "calls": [{"tool": "browser_take_screenshot", "arguments": {"filename": "inventory.png"}}],
}


class LocalBrowser:
    """Stand in for the SDK host. Storage and publication are unmodified."""

    def __init__(self, root, data_dir, *, publish, read_only, **kwargs):
        assert read_only
        self.publish = publish

    async def preflight(self, *args, **kwargs):
        pass

    async def run(self, argv, cwd, sink, **kwargs):
        image = await self.publish(PNG, "image/png", "inventory.png")
        step = {"tool": "browser_take_screenshot", "status": "success", "artifacts": [image]}
        data = json.dumps({"backend": "playwright_sdk", "assertions": 0, "steps": [step]}).encode()
        await sink("stdout", data)
        return ProcessResult(0, "completed", data, b"")


async def capture_browser(directory: Path) -> Path:
    root = directory / "inventory"
    profile = directory / "profile"
    profile.mkdir()
    text = f'Check index.html in "{root}" with run_browser and keep a screenshot.'
    plan = [
        {"workspace_reference": str(root), "outcome": "Open index.html and capture a screenshot."}
    ]
    owner = {"input_revision": 1, "quote": text, "owner_index": 0, "participant_indices": [0]}
    answers = iter([tool_stream([("run_browser", SCREENSHOT)])])

    async def respond(_):
        return next(answers, chat_stream())

    with (
        patch.object(browser_tools, "BrowserSdkExecutor", LocalBrowser),
        patch.object(
            browser_tools, "browser_arguments", lambda raw: [sys.executable, __file__, raw]
        ),
        patch.object(
            execution_preflight,
            "observe_environment",
            AsyncMock(
                return_value=(
                    float("inf"),
                    {"browser_control": "playwright_sdk_webkit_explicit_only"},
                )
            ),
        ),
    ):
        async with dispatch_service(
            profile, plan, source_assignments=[owner], main_reply=respond, hold_execution=True
        ) as (app, client, release, entered, _):
            await register(client, root, "Inventory")
            (root / "index.html").write_text("<h1>Inventory</h1>", encoding="utf8")
            epoch = await allow_dispatch(client)
            reply = await client.post(
                ROOT + "/objectives",
                headers=key("screenshot"),
                json={
                    "database_epoch": epoch,
                    "text": text,
                    "execution_settings": {"permission_level": "workspace_full"},
                },
            )
            goal = reply.raise_for_status().json()["objective_id"]
            await asyncio.wait_for(entered.wait(), 10)
            (task,) = await task_rows(client, goal)
            task = (await client.get(f"{ROOT}/tasks/{task['id']}")).raise_for_status().json()
            release.set()
            await wait_status(client, task["run_id"], "succeeded")
            await save_reference(directory, app, client, task["id"])
    return stopped_copy(profile / "zeek.db")


async def save_reference(directory, app, client, task_id):
    task = (await client.get(f"{ROOT}/tasks/{task_id}")).raise_for_status().json()
    report = task["browser_report"]
    scope = {
        "session_id": task["session_id"],
        "run_id": report["run_id"],
        "generation": report["generation"],
        "report_id": report["report_artifact_id"],
    }
    path = f"/api/v1/processes/{report['process_id']}/browser-screenshots"
    before = (await client.get(path, params=scope)).raise_for_status().json()
    (image,) = before["items"]
    assert image["filename"] == "inventory.png" and image["step"] == 0
    output = await client.get(f"/api/v1/artifacts/{report['report_artifact_id']}/content")
    (capture,) = output.raise_for_status().json()["steps"][0]["artifacts"]
    assert capture["artifact_id"] == image["artifact_id"]
    source = await client.get(f"/api/v1/artifacts/{image['artifact_id']}/content")
    assert source.raise_for_status().content == PNG
    async with app.state.connections.business.transaction() as tx:
        _, files, _ = await capture_export(
            tx,
            task["session_id"],
            ExportOptions(format="json", include_artifacts=True),
            ExportSettings().max_bytes,
        )
    baseline = {
        "task": task_id,
        "report": report,
        "scope": scope,
        "listing": before,
        "exports": {file.id: file.digest for file in files},
    }
    assert report["report_artifact_id"] in baseline["exports"]
    (directory / "browser.json").write_text(json.dumps(baseline), encoding="utf8")
