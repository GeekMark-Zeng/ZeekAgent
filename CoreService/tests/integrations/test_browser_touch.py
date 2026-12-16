"""The broker must only acknowledge touch from the current Chromium action."""

import asyncio
import json

import pytest
from pydantic import ValidationError

from tests.integrations.test_desktop_browser_host import paired
from zeekagent.domain.browser_tools import ASSERTION_TOOLS, BrowserScenario
from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.browser.api.browser_sdk_runtime import browser_arguments
from zeekagent.modules.capabilities.browser.api.desktop_executor import DesktopBrowserExecutor


def scenario(**changes):
    return {
        "entry_path": "index.html",
        "input_paths": ["index.html"],
        "engine": "chromium",
        "calls": [
            {"tool": "browser_resize", "arguments": {"width": 390, "height": 844}},
            {"tool": "browser_tap", "arguments": {"target": "#start"}},
            {"tool": "browser_verify_text_visible", "arguments": {"text": "Playing"}},
        ],
        **changes,
    }


def test_touch_is_an_explicit_action_and_never_an_assertion():
    serialized = json.dumps(scenario())
    assert browser_arguments(serialized)[-1] == serialized
    assert "browser_tap" not in ASSERTION_TOOLS


def test_touch_requires_the_paired_chromium_host():
    with pytest.raises(ValidationError, match="paired Chromium"):
        BrowserScenario.model_validate(scenario(engine="webkit"))


@pytest.mark.parametrize(
    "arguments",
    [{}, {"target": ""}, {"target": "#start", "is_trusted": True}, {"x": 1, "y": 1}],
)
def test_invalid_touch_parameters_are_rejected_before_runtime(arguments):
    value = scenario()
    value["calls"][1]["arguments"] = arguments
    with pytest.raises(ServiceError, match="No browser action"):
        browser_arguments(json.dumps(value))


def observation():
    return {
        "browser_step": 1,
        "target": "#start",
        "pointer_type": "touch",
        "is_trusted": True,
        "contacts": 1,
        "events": ["pointerdown", "touchstart", "pointerup", "touchend"],
        "viewport_width": 390,
        "viewport_height": 844,
    }


@pytest.mark.parametrize(
    "change",
    [
        None,
        {"pointer_type": "mouse"},
        {"is_trusted": 1},
        {"is_trusted": False},
        {"contacts": 2},
        {"target": "#different"},
        {"browser_step": 2},
        {"events": ["touchstart"]},
        {"viewport_width": 1280},
        {"viewport_height": 843},
    ],
)
async def test_missing_or_mismatched_touch_receipt_fails_before_next_action(tmp_path, change):
    host, epoch = paired()
    checkpoints = []

    async def sink(stream, data):
        if stream == "stderr":
            checkpoints.append(json.loads(data))

    running = asyncio.create_task(
        DesktopBrowserExecutor(tmp_path, host, lambda: {}, None).run(
            [json.dumps(scenario())], tmp_path, sink, timeout_seconds=3, max_output_bytes=100000
        )
    )
    async with asyncio.timeout(2):
        identifier = (await host.events.get())["execution_id"]
        host.claim(identifier, epoch)

        async def submit(kind, **payload):
            return await host.report(
                identifier,
                epoch,
                {"sequence": len(checkpoints) + 1, "kind": kind, "payload": payload},
            )

        await submit(
            "ready",
            security={
                "renderer_sandbox": True,
                "node_integration_disabled": True,
                "isolated_session": True,
            },
        )
        for index, tool in enumerate(["browser_navigate", "browser_resize", "browser_tap"]):
            await submit("intent", index=index, tool=tool)
            step = {"tool": tool, "status": "success"}
            if tool == "browser_tap" and change is not None:
                step["touch"] = observation() | change
            response = await submit("step", index=index, step=step)
        await submit("done")
        result = await running
    assert "touch" in response["assertion_error"].lower()
    assert result.exit_code != 0
    assert json.loads(result.stdout)["steps"][-1]["status"] == "error"
