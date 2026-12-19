"""A real SDK browser result survives durable tool replay without a second process."""

import json
import sys

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows
from tests.runtime.test_file_tools import install_transport, messages, workspace_session


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native browser boundary")
async def test_real_sdk_tool_retains_assertions_images_and_replays_from_the_saved_operation(
    execution, tmp_path, monkeypatch
):
    import zeekagent.adapters.engines.langgraph.agent.internal.tools.browser_tools as module

    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    launched = 0
    real_executor = module.BrowserSdkExecutor

    class CountedExecutor(real_executor):
        async def run(self, *args, **kwargs):
            nonlocal launched
            launched += 1
            return await super().run(*args, **kwargs)

    original = module.BrowserValidation.execute

    async def recover(self, *args, **kwargs):
        first = await original(self, *args, **kwargs)
        recovered = await original(module.BrowserValidation(self.tools), *args, **kwargs)
        assert recovered == first
        return first

    monkeypatch.setattr(module, "BrowserSdkExecutor", CountedExecutor)
    monkeypatch.setattr(module.BrowserValidation, "execute", recover)
    install_transport(
        execution,
        [
            (
                "write_file",
                {
                    "path": "index.html",
                    "content": "<button onclick=\"this.textContent='passed'\">Start</button>",
                },
            ),
            (
                "run_browser",
                {
                    "engine": "webkit",
                    "entry_path": "index.html",
                    "input_paths": ["index.html"],
                    "calls": [
                        {"tool": "browser_click", "arguments": {"target": "button"}},
                        {"tool": "browser_verify_text_visible", "arguments": {"text": "passed"}},
                        {"tool": "browser_take_screenshot", "arguments": {"type": "png"}},
                    ],
                },
            ),
        ],
    )
    run = await accept(runs, session)
    await driver.execute(await runs.claim("real-sdk-delivery"))
    assert (await runs.get(run.id)).status == "succeeded"
    assert launched == 1
    operations = await effect_rows(runs, run.id)
    operation = next(
        item
        for item in operations
        if item["normalized_action"].get("validation_backend") == "playwright_sdk"
    )
    assert operation["result"]["exit_code"] == 0
    assert operation["normalized_action"]["browser_engine"] == "webkit"
    history = await messages(runs, session)
    block = next(
        block
        for item in history
        for block in item["content_blocks"]
        if block.get("tool_name") == "run_browser" and block["type"] == "tool_result"
    )
    assert block["data"]["native_tool_result"] is True
    from zeekagent.adapters.engines.langgraph.execution.internal.runtime.mcp_content import (
        McpResultLoader,
    )

    restored = await McpResultLoader(driver.processes.artifacts)(block["artifact_id"])
    content = restored.content
    text = (
        content
        if isinstance(content, str)
        else next(
            block["text"]
            for block in content
            if isinstance(block, dict) and block.get("type") == "text"
        )
    )
    result = json.loads(text)
    assert result["browser"]["assertions"] == 1
    assert result["browser"]["engine"] == "webkit"
    images = [
        image
        for step in result["browser"]["steps"]
        for image in step["artifacts"]
        if image["media_type"] == "image/png"
    ]
    assert len(images) == 1
    _, data = await driver.processes.artifacts.content(images[0]["artifact_id"])
    assert data.startswith(b"\x89PNG")
