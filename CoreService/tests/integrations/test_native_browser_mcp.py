"""Exercise the real official MCP server under the native snapshot boundary."""

import asyncio
import shutil
import sys
from pathlib import Path

import pytest

from zeekagent.integrations.mcp_rounds import ManagedMcpClient
from zeekagent.integrations.mcp_session import McpSession
from zeekagent.integrations.native_mcp import NativeMcpChannel, NativeMcpSpec, NativeMcpTransport

RUNTIME = Path(__file__).parents[2] / "src/builtin/browser_mcp"


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native browser boundary")
async def test_real_mcp_browser_observes_clicks_and_cannot_change_source(tmp_path):
    if not (RUNTIME / "node_modules/@playwright/mcp/cli.js").is_file():
        pytest.skip("Install the pinned browser MCP runtime before this integration test.")
    node = shutil.which("node")
    assert node
    root = tmp_path / "snapshot"
    root.mkdir()
    source = "<button onclick=\"this.textContent='passed'\">Click</button>"
    (root / "index.html").write_text(source)
    outside = tmp_path / "original"
    outside.mkdir()
    (outside / "secret.txt").write_text("not a browser input")
    spec = NativeMcpSpec(
        root,
        tmp_path / "service",
        (node, str(RUNTIME / "launch.cjs"), str(RUNTIME), str(root)),
        (RUNTIME,),
        (outside,),
    )
    channel = NativeMcpChannel(spec)

    async def authorize():
        pass

    actor = McpSession(ManagedMcpClient(NativeMcpTransport(channel, authorize), timeout=20))
    try:
        async with asyncio.timeout(45):
            await actor.start()
            catalog = {tool["name"]: tool for tool in actor.catalog()}
            from zeekagent.domain.browser_tools import ALLOWED_TOOLS

            assert ALLOWED_TOOLS <= catalog.keys(), sorted(ALLOWED_TOOLS - catalog.keys())
            assert {
                "browser_navigate",
                "browser_click",
                "browser_take_screenshot",
            } <= catalog.keys()
            result = await actor.invoke(
                "browser_navigate", {"url": "https://preview.zeek.invalid/index.html"}, "navigate"
            )
            assert result.status == "success", str(result.content)[:1500]
            result = await actor.invoke("browser_click", {"target": "button"}, "click")
            assert result.status == "success", str(result.content)[:1500]
            result = await actor.invoke(
                "browser_evaluate",
                {"function": "() => document.querySelector('button').textContent"},
                "read-result",
            )
            assert result.status == "success", str(result.content)[:1500]
            assert "passed" in str(result.content)
            result = await actor.invoke(
                "browser_evaluate",
                {
                    "function": (
                        "async () => Promise.all(['http://127.0.0.1:1', "
                        "'https://example.com', 'file:///C:/Windows/win.ini']"
                        ".map(async url => { try { await fetch(url); "
                        "return 'escaped'; } catch { return 'blocked'; } }))"
                    )
                },
                "denied-access",
            )
            assert result.status == "success"
            assert "escaped" not in str(result.content)
            assert "blocked" in str(result.content)
            result = await actor.invoke("browser_take_screenshot", {"type": "png"}, "screenshot")
            assert result.status == "success", str(result.content)[:1000]
            assert any(
                isinstance(block, dict) and block.get("type") in {"image", "image_url"}
                for block in result.content
            )
    finally:
        await actor.close()
    assert (root / "index.html").read_text() == source
    assert list(root.iterdir()) == [root / "index.html"]
    assert (outside / "secret.txt").read_text() == "not a browser input"
    assert not list((tmp_path / "service/mcp-sandboxes").iterdir())


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native browser boundary")
@pytest.mark.parametrize("valid", [False, True])
async def test_browser_scenario_checks_contract_before_actions_and_reopens_saved_state(
    tmp_path, valid
):
    import json

    from zeekagent.domain.browser_tools import BrowserScenario
    from zeekagent.integrations.browser_mcp_process import BrowserMcpExecutor
    from zeekagent.integrations.browser_mcp_runtime import browser_arguments

    root = tmp_path / "snapshot"
    root.mkdir()
    (root / "index.html").write_text(
        "<button onclick=\"localStorage.setItem('state','saved');"
        "this.textContent='clicked'\">Save</button>"
        "<p id='state'></p><script>document.querySelector('#state').textContent="
        "localStorage.getItem('state')||'empty'</script>"
    )
    calls = [{"tool": "browser_click", "arguments": {"target": "button"}}]
    if valid:
        calls.extend(
            [
                {
                    "tool": "browser_navigate",
                    "arguments": {"url": "https://preview.zeek.invalid/index.html"},
                },
                {"tool": "browser_verify_text_visible", "arguments": {"text": "saved"}},
            ]
        )
    else:
        calls.append({"tool": "browser_click", "arguments": {"target": 123}})
    scenario = BrowserScenario(entry_path="index.html", input_paths=["index.html"], calls=calls)

    async def sink(stream, data):
        pass

    result = await BrowserMcpExecutor(root, tmp_path / "service").run(
        browser_arguments(scenario.model_dump_json()),
        root,
        sink,
        timeout_seconds=30,
        max_output_bytes=1024 * 1024,
    )
    report = json.loads(result.stdout)
    if valid:
        assert result.exit_code == 0, report
        assert report["assertions"] == 1
        assert report["completed_calls"] == 4
    else:
        assert result.exit_code == 1
        assert report["completed_calls"] == 0
        assert "calls[1]" in report["error"]
        assert "browser_click" in report["tool_schemas"]
    assert not list((tmp_path / "service/mcp-sandboxes").iterdir())


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native browser boundary")
async def test_browser_cancellation_keeps_observations_and_cleans_owned_worker(tmp_path):
    import json

    from zeekagent.domain.browser_tools import BrowserScenario
    from zeekagent.integrations.browser_mcp_process import BrowserMcpExecutor
    from zeekagent.integrations.browser_mcp_runtime import browser_arguments

    root = tmp_path / "snapshot"
    root.mkdir()
    (root / "index.html").write_text("<button>Start</button>")
    stop = asyncio.Event()
    scenario = BrowserScenario.model_validate(
        {
            "entry_path": "index.html",
            "input_paths": ["index.html"],
            "calls": [{"tool": "browser_click", "arguments": {"target": "button"}}],
        }
    )

    async def sink(stream, data):
        if stream == "stderr":
            stop.set()

    result = await BrowserMcpExecutor(root, tmp_path / "service").run(
        browser_arguments(scenario.model_dump_json()),
        root,
        sink,
        timeout_seconds=30,
        max_output_bytes=1024 * 1024,
        stop=stop,
    )
    assert result.reason == "cancelled"
    assert json.loads(result.stdout)["completed_calls"] == 1
    assert not list((tmp_path / "service/mcp-sandboxes").iterdir())


@pytest.mark.skipif(sys.platform != "win32", reason="Windows native browser boundary")
@pytest.mark.parametrize("filename", [None, "narrow-360.png"])
async def test_scenario_retains_assertions_snapshots_and_images_after_worker_cleanup(
    tmp_path, filename
):
    import hashlib
    import json

    from zeekagent.domain.browser_tools import BrowserScenario
    from zeekagent.integrations.browser_mcp_process import BrowserMcpExecutor
    from zeekagent.integrations.browser_mcp_runtime import browser_arguments

    if not (RUNTIME / "node_modules/@playwright/mcp/cli.js").is_file():
        pytest.skip("Install the pinned browser MCP runtime before this integration test.")
    root = tmp_path / "snapshot"
    root.mkdir()
    (root / "index.html").write_text(
        "<button id='start' onclick=\"this.textContent='passed'\">Click</button>"
        + "".join(f"<button disabled>Berth {index}</button>" for index in range(100))
    )
    scenario = BrowserScenario.model_validate(
        {
            "entry_path": "index.html",
            "input_paths": ["index.html"],
            "calls": [
                {"tool": "browser_click", "arguments": {"target": "#start"}},
                {
                    "tool": "browser_verify_text_visible",
                    "arguments": {"text": "passed"},
                    "requirement": "The button changes state",
                },
                {
                    "tool": "browser_take_screenshot",
                    "arguments": {
                        "type": "png",
                        **({"filename": filename} if filename else {}),
                    },
                },
            ],
        }
    )
    blobs = {}

    async def publish(data, media, filename):
        identifier = f"artifact-{len(blobs)}-{hashlib.sha256(data).hexdigest()}"
        blobs[identifier] = data
        return {"artifact_id": identifier, "media_type": media, "filename": filename}

    async def sink(stream, data):
        pass

    result = await BrowserMcpExecutor(root, tmp_path / "service", publish=publish).run(
        browser_arguments(scenario.model_dump_json()),
        root,
        sink,
        timeout_seconds=30,
        max_output_bytes=1024 * 1024,
    )
    report = json.loads(result.stdout)
    assert result.exit_code == 0, report
    assert report["assertions"] == 1
    assert report["steps"][2]["requirement"] == "The button changes state"
    snapshot = report["steps"][0]["snapshots"][0]
    assert snapshot["complete"] and "button" in snapshot["text"]
    assert blobs[snapshot["artifact_id"]].decode() == snapshot["text"]
    from zeekagent.runtime.browser_evidence import project_browser_report

    projected = project_browser_report(report)
    difference = projected["steps"][1]["snapshots"][0]
    assert difference["base_step"] == 0 and "passed" in difference["unified_diff"]
    assert report["steps"][1]["snapshots"][0]["text"]
    images = [
        item
        for step in report["steps"]
        for item in step["artifacts"]
        if item["media_type"] == "image/png"
    ]
    assert len(images) == 1
    assert blobs[images[0]["artifact_id"]].startswith(b"\x89PNG")
    assert sorted(path.name for path in root.iterdir()) == ["index.html"]
    assert not list((tmp_path / "service/mcp-sandboxes").iterdir())
