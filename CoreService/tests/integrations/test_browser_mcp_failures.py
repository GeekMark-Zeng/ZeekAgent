"""Browser failures must preserve their cause without replaying later actions."""

import json
import shutil
import sys

import pytest
from langchain_core.messages import ToolMessage

from zeekagent.domain.browser_tools import BrowserScenario
from zeekagent.integrations.browser_mcp_process import BrowserMcpExecutor, failed_tool_summary
from zeekagent.integrations.browser_mcp_runtime import browser_arguments

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows native browser boundary")


async def discard_output(stream, data):
    pass


async def test_failed_browser_assertion_has_a_cause_and_does_not_execute_later_calls(tmp_path):
    root = tmp_path / "snapshot"
    root.mkdir()
    (root / "index.html").write_text("<button>Start</button>")
    scenario = BrowserScenario.model_validate(
        {
            "entry_path": "index.html",
            "input_paths": ["index.html"],
            "calls": [
                {"tool": "browser_verify_text_visible", "arguments": {"text": "Not present"}},
                {"tool": "browser_click", "arguments": {"target": "button"}},
            ],
        }
    )
    result = await BrowserMcpExecutor(root, tmp_path / "service").run(
        browser_arguments(scenario.model_dump_json()),
        root,
        discard_output,
        timeout_seconds=30,
        max_output_bytes=1024 * 1024,
    )
    report = json.loads(result.stdout)
    assert result.exit_code == 1
    assert result.reason == "error"
    assert "browser_verify_text_visible" in report["error"]
    assert "Text not found" in report["error"]
    assert report["completed_calls"] == 2
    assert [step["status"] for step in report["steps"]] == ["success", "error"]
    assert report["assertions"] == 0
    assert not list((tmp_path / "service/mcp-sandboxes").iterdir())


async def test_browser_startup_failure_keeps_bounded_native_stderr_after_cleanup(
    tmp_path, monkeypatch
):
    from zeekagent.integrations import browser_mcp_process

    root = tmp_path / "snapshot"
    root.mkdir()
    (root / "index.html").write_text("<button>Start</button>")
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "launch.cjs").write_text(
        "require('node:fs').writeSync(2, 'x'.repeat(12000) + '\\n'"
        " + 'Browser launch denied: native boundary rejected initialization.\\n');"
        "process.exitCode = 7;"
    )
    monkeypatch.setattr(browser_mcp_process, "runtime_directory", lambda: runtime)
    node = shutil.which("node")
    assert node
    scenario = BrowserScenario(entry_path="index.html", input_paths=["index.html"])
    result = await BrowserMcpExecutor(root, tmp_path / "service").run(
        [node, scenario.model_dump_json()],
        root,
        discard_output,
        timeout_seconds=20,
        max_output_bytes=1024 * 1024,
    )
    report = json.loads(result.stdout)
    assert result.exit_code == 1 and result.reason == "error"
    assert "Browser launch denied: native boundary rejected initialization." in report["error"]
    assert len(report["error"]) <= 2000
    assert report["completed_calls"] == 0
    assert report["assertions"] == 0
    assert not list((tmp_path / "service/mcp-sandboxes").iterdir())
    assert sorted(path.name for path in root.iterdir()) == ["index.html"]


@pytest.mark.parametrize("structured", [False, True])
def test_launch_summary_reports_exit_code_without_inventing_its_cause(structured):
    text = (
        "### Error\nBrowser closed during initialization.\nBrowser logs:\n"
        + "verbose launch arguments " * 200
        + "\n<process did exit: exitCode=-2147483645, signal=null>"
    )
    result = ToolMessage(
        content=[{"type": "text", "text": text}] if structured else text,
        tool_call_id="launch",
        status="error",
    )
    summary = failed_tool_summary("browser_navigate", result)
    assert summary == (
        "browser_navigate failed: Browser closed during initialization. "
        "Browser exit code: 0x80000003."
    )
