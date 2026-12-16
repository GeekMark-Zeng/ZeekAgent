"""Exercise the real paired worker, input shield and a fresh Chromium partition per call."""

import json
import os
import secrets
import sys
from unittest.mock import AsyncMock

import pytest

from tests.api.hyperagent_paired_browser import loopback_listener, paired_browser
from zeekagent.config import AppSettings
from zeekagent.modules.capabilities.browser.api.browser_sdk_runtime import browser_arguments
from zeekagent.modules.capabilities.browser.api.desktop_executor import DesktopBrowserExecutor
from zeekagent.modules.service.bootstrap import create_app

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("STUDIO_LIVE_RUNTIME") != "1",
    reason="Requires the installed Electron host",
)

PAGE = """<!doctype html><meta name="viewport" content="width=device-width">
<button id="start"><span>Start</span></button><output id="value">0</output>
<div style="opacity:0"><button id="invisible">Invisible</button></div>
<button id="covered" style="position:fixed;bottom:0">Covered</button>
<div style="position:fixed;bottom:0;left:0;width:100%;height:40px"></div>
<script>
const counts = {touch: 0, clicks: 0, pointer: ""};
start.addEventListener("pointerdown", e => {if(e.isTrusted) counts.pointer = e.pointerType});
start.addEventListener("touchstart", e => {if(e.isTrusted) ++counts.touch});
start.onclick = e => {
  if (e.isTrusted) {
    localStorage.setItem("count", ++counts.clicks);
    document.querySelector("output").textContent = counts.clicks;
  }
};
</script>"""


@pytest.fixture
async def run_owned(tmp_path):
    root = tmp_path / "snapshot"
    root.mkdir()
    (root / "index.html").write_text(PAGE, encoding="utf8")
    secret = secrets.token_hex(32)
    with loopback_listener() as listener:
        app = create_app(
            AppSettings(data_dir=tmp_path / "service", port=listener.getsockname()[1]),
            browser_host_secret=secret,
            start_executor=False,
        )
        async with (
            app.router.lifespan_context(app),
            paired_browser(app, tmp_path / "owner", secret, listener, background=True),
        ):

            async def run(calls):
                scenario = {
                    "entry_path": "index.html",
                    "input_paths": ["index.html"],
                    "calls": calls,
                }
                owner = dict(
                    session_id="owned",
                    run_id="test",
                    generation=1,
                    operation_id=secrets.token_hex(),
                )
                result = await DesktopBrowserExecutor(
                    root, app.state.browser_host, lambda: owner, None
                ).run(
                    browser_arguments(json.dumps(scenario)),
                    root,
                    AsyncMock(),
                    timeout_seconds=30,
                    max_output_bytes=1_000_000,
                )
                return json.loads(result.stdout)

            yield run


def compare(expression, value):
    return {
        "tool": "browser_verify_expression",
        "arguments": {"function": "() => " + expression, "expected": value},
    }


async def test_one_trusted_contact_per_tap_across_resizes_and_no_carryover(run_owned):
    calls = []
    for seq, (width, height) in enumerate([(1280, 800), (390, 844)], start=1):
        calls.extend(
            [
                {"tool": "browser_resize", "arguments": {"width": width, "height": height}},
                {"tool": "browser_tap", "arguments": {"target": "#start"}},
                {"tool": "browser_verify_text_visible", "arguments": {"text": str(seq)}},
                compare("counts", {"touch": seq, "clicks": seq, "pointer": "touch"}),
            ]
        )
    report = await run_owned(calls)
    assert not report["error"], report["error"]
    taps = [step["touch"] for step in report["steps"] if step["tool"] == "browser_tap"]
    assert [(item["browser_step"], item["viewport_width"]) for item in taps] == [
        (1, 1280),
        (5, 390),
    ]
    assert report["assertions"] == 4
    separate = await run_owned(
        [
            compare("localStorage.getItem('count') === null", True),
            {"tool": "browser_click", "arguments": {"target": "#start"}},
            compare("counts", {"touch": 0, "clicks": 1, "pointer": "mouse"}),
        ]
    )
    assert not separate["error"], separate["error"]
    assert all("touch" not in step for step in separate["steps"])


async def test_obscured_control_does_not_receive_a_tap_or_continue_the_scenario(run_owned):
    result = await run_owned(
        [
            {"tool": "browser_tap", "arguments": {"target": "#covered"}},
            compare("counts.clicks", 1),
        ]
    )
    assert "obscured" in result["error"]
    assert result["steps"][-1]["tool"] == "browser_tap"
    assert result["assertions"] == 0


async def test_fully_transparent_control_is_not_a_visible_touch_target(run_owned):
    result = await run_owned(
        [
            {"tool": "browser_tap", "arguments": {"target": "#invisible"}},
            compare("counts.touch", 0),
        ]
    )
    assert "visible" in result["error"]
    assert result["steps"][-1]["tool"] == "browser_tap"
    assert result["assertions"] == 0
