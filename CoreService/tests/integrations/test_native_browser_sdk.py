"""Exercise SDK engines through the actual immutable native process boundary."""

import asyncio
import hashlib
import json
import subprocess
import sys

import pytest

from zeekagent.domain.browser_tools import BrowserScenario
from zeekagent.modules.capabilities.browser.internal.integrations.browser_sdk_process import (
    BrowserSdkExecutor,
)
from zeekagent.modules.capabilities.browser.internal.integrations.browser_sdk_runtime import (
    browser_arguments,
    node_executable,
    runtime_directory,
)

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows native browser boundary")


def test_native_webview_host_refuses_to_launch_outside_an_appcontainer(tmp_path):
    from zeekagent.modules.capabilities.browser.internal.integrations.browser_sdk_runtime import (
        runtime_directory,
        webview_runtime,
    )

    profile = tmp_path / "profile"
    result = subprocess.run(
        [
            str(runtime_directory() / "host.exe"),
            str(webview_runtime()),
            str(profile),
            str(tmp_path),
        ],
        capture_output=True,
        timeout=5,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    assert (
        result.returncode == 8 and b"AppContainer and an owning Job are required" in result.stdout
    )
    assert not profile.exists()


async def execute(
    tmp_path,
    calls,
    *,
    engine="webview2",
    sink=None,
    stop=None,
    seconds=30,
    html=None,
    prevalidate=True,
):
    root = tmp_path / "snapshot"
    root.mkdir(exist_ok=True)
    source = (
        "<!doctype html><html><meta charset='utf-8'><title>SDK verification</title>"
        "<style>body{margin:16px}button{min-height:44px}</style>"
        "<button onclick=\"window.trusted=event.isTrusted;localStorage.setItem('state','saved');"
        "this.textContent='passed'\">Start</button><p id='state'></p>"
        "<script>document.querySelector('#state').textContent=localStorage.getItem('state')"
        "||'empty';document.onkeydown=e=>{window.keyCount=(window.keyCount||0)+1;window.keyTrusted=e.isTrusted;};</script></html>"
    )
    if html is not None:
        source = html
    (root / "index.html").write_text(source)
    denied = tmp_path / "original"
    denied.mkdir(exist_ok=True)
    (denied / "secret.txt").write_text("not a browser input")
    blobs = {}

    async def publish(data, media, filename):
        identifier = hashlib.sha256(data).hexdigest()
        blobs[identifier] = data
        return {"artifact_id": identifier, "media_type": media, "filename": filename}

    async def discard(stream, data):
        pass

    scenario = BrowserScenario.model_validate(
        {
            "entry_path": "index.html",
            "input_paths": ["index.html"],
            "calls": calls,
            "engine": engine,
        }
    )
    result = await BrowserSdkExecutor(
        root, tmp_path / "service", denied_paths=(denied,), publish=publish
    ).run(
        browser_arguments(scenario.model_dump_json())
        if prevalidate
        else [
            str(node_executable()),
            str(runtime_directory() / "launch.cjs"),
            scenario.model_dump_json(),
        ],
        root,
        sink or discard,
        timeout_seconds=seconds,
        max_output_bytes=1024 * 1024,
        stop=stop,
    )
    assert (root / "index.html").read_text() == source
    assert (denied / "secret.txt").read_text() == "not a browser input"
    assert list(root.iterdir()) == [root / "index.html"]
    sandboxes = tmp_path / "service/browser-sandboxes"
    assert not sandboxes.exists() or not list(sandboxes.iterdir())
    return result, json.loads(result.stdout), blobs


@pytest.mark.parametrize("engine", ["webview2", "webkit"])
async def test_key_sequence_delivers_ordered_trusted_down_and_up_events(tmp_path, engine):
    html = (
        "<!doctype html><title>Native key sequence</title><body><p>Ready</p><script>"
        "window.events=[];window.trusted=true;"
        "for(const type of ['keydown','keyup'])document.addEventListener(type,e=>{"
        "window.events.push(type+':'+e.key);window.trusted=window.trusted&&e.isTrusted;});"
        "</script></body>"
    )
    result, report, _ = await execute(
        tmp_path,
        [
            {"tool": "browser_press_keys", "arguments": {"keys": ["ArrowRight", "ArrowDown", "z"]}},
            {
                "tool": "browser_verify_expression",
                "arguments": {
                    "function": "() => ({events:window.events,trusted:window.trusted})",
                    "expected": {
                        "events": [
                            "keydown:ArrowRight", "keyup:ArrowRight",
                            "keydown:ArrowDown", "keyup:ArrowDown", "keydown:z", "keyup:z",
                        ],
                        "trusted": True,
                    },
                },
                "requirement": (
                    "Every requested key arrives in order as native input and is released"
                ),
            },
        ],
        engine=engine,
        html=html,
    )
    assert result.exit_code == 0, report
    assert report["assertions"] == 1


@pytest.mark.parametrize("engine", ["webview2", "webkit"])
async def test_native_key_hold_updates_a_running_loop_and_releases_the_key(tmp_path, engine):
    html = (
        "<!doctype html><title>Held native input</title><body><p>Ready</p><script>"
        "window.held=false;window.moves=0;window.downCount=0;window.upCount=0;window.trusted=true;"
        "document.addEventListener('keydown',e=>{if(e.key==='ArrowRight'){"
        "window.held=true;window.downAt=performance.now();window.downCount++;"
        "window.trusted=window.trusted&&e.isTrusted;}});"
        "document.addEventListener('keyup',e=>{if(e.key==='ArrowRight'){"
        "window.held=false;window.heldFor=performance.now()-window.downAt;window.upCount++;"
        "window.trusted=window.trusted&&e.isTrusted;}});"
        "setInterval(()=>{if(window.held)window.moves++;},20);</script></body>"
    )
    result, report, _ = await execute(
        tmp_path,
        [
            {"tool": "browser_press_key", "arguments": {"key": "ArrowRight", "hold_ms": 350}},
            {
                "tool": "browser_verify_expression",
                "arguments": {
                    "function": "() => ({moved:window.moves>0,released:!window.held,"
                    "trusted:window.trusted,down:window.downCount,up:window.upCount,"
                    "heldLongEnough:window.heldFor>=300})",
                    "expected": {
                        "moved": True, "released": True, "trusted": True,
                        "down": 1, "up": 1, "heldLongEnough": True,
                    },
                },
                "requirement": (
                    "Native held input updates the live loop before its matching release"
                ),
            },
        ],
        engine=engine,
        html=html,
    )
    assert result.exit_code == 0, report
    assert report["assertions"] == 1
    if engine == "webview2":
        assert report["security"] == {
            "all_in_owner_job": True,
            "all_appcontainer": True,
            "renderer_win32k_lockdown": True,
        }


async def test_failed_key_sequence_preserves_the_completed_prefix_without_running_assertions(
    tmp_path,
):
    result, report, _ = await execute(
        tmp_path,
        [
            {"tool": "browser_press_keys", "arguments": {"keys": ["K", "NotAKnownBrowserKey"]}},
            {"tool": "browser_verify_expression", "arguments": {"function": "() => true"}},
        ],
    )
    assert result.exit_code != 0
    assert "stopped after 1 of 2 presses" in report["error"]
    assert report["assertions"] == 0


@pytest.mark.parametrize("engine", ["webview2", "webkit"])
async def test_sdk_delivers_first_keyboard_input_without_a_pointer_warmup(tmp_path, engine):
    result, report, _ = await execute(
        tmp_path,
        [
            {
                "tool": "browser_navigate",
                "arguments": {"url": "https://preview.zeek.invalid/index.html"},
            },
            {"tool": "browser_press_key", "arguments": {"key": "K"}},
            {
                "tool": "browser_verify_expression",
                "arguments": {
                    "function": "() => ({count:window.keyCount||0,"
                    "trusted:window.keyTrusted===true})",
                    "expected": {"count": 1, "trusted": True},
                },
                "requirement": "The first native key reaches the loaded page without a click",
            },
            {
                "tool": "browser_evaluate",
                "arguments": {"function": "() => document.querySelector('button').focus()"},
            },
            {"tool": "browser_press_key", "arguments": {"key": "Enter"}},
            {
                "tool": "browser_verify_expression",
                "arguments": {
                    "function": "() => ({label:document.querySelector('button').textContent,"
                    "trusted:window.trusted===true})",
                    "expected": {"label": "passed", "trusted": True},
                },
                "requirement": "Native Enter activates the focused control",
            },
            {"tool": "browser_reload", "arguments": {}},
            {"tool": "browser_press_key", "arguments": {"key": "K"}},
            {
                "tool": "browser_verify_expression",
                "arguments": {
                    "function": "() => ({count:window.keyCount||0,"
                    "trusted:window.keyTrusted===true})",
                    "expected": {"count": 1, "trusted": True},
                },
                "requirement": "A reload retains native keyboard delivery",
            },
        ],
        engine=engine,
    )
    assert result.exit_code == 0, report
    assert report["assertions"] == 3


@pytest.mark.parametrize("engine", ["webview2", "webkit"])
async def test_sdk_explains_and_enforces_fresh_storage_between_scenarios(tmp_path, engine):
    first, first_report, _ = await execute(
        tmp_path,
        [{"tool": "browser_click", "arguments": {"target": "button"}}],
        engine=engine,
    )
    second, report, _ = await execute(
        tmp_path,
        [{"tool": "browser_verify_text_visible", "arguments": {"text": "empty"}}],
        engine=engine,
    )
    assert first.exit_code == second.exit_code == 0
    assert report["assertions"] == 1
    assert (
        report["context_lifecycle"]
        == first_report["context_lifecycle"]
        == {
            "before_entry": "fresh_browser_with_empty_storage",
            "within_scenario": "reload_retains_storage",
            "between_calls": "no_page_or_storage_carryover",
        }
    )


@pytest.mark.parametrize("engine", ["webview2", "webkit"])
async def test_sdk_observes_trusted_input_storage_and_pixels_without_host_access(tmp_path, engine):
    result, report, blobs = await execute(
        tmp_path,
        [
            {"tool": "browser_click", "arguments": {"target": "button"}},
            {"tool": "browser_press_key", "arguments": {"key": "K"}},
            {
                "tool": "browser_evaluate",
                "arguments": {"function": "() => ({mouse:window.trusted,key:window.keyTrusted})"},
            },
            {
                "tool": "browser_navigate",
                "arguments": {"url": "https://preview.zeek.invalid/index.html"},
            },
            {
                "tool": "browser_verify_text_visible",
                "arguments": {"text": "saved"},
                "requirement": "Storage survives reload",
            },
            {"tool": "browser_resize", "arguments": {"width": 360, "height": 780}},
            {
                "tool": "browser_take_screenshot",
                "arguments": {"type": "png", "filename": "narrow.png"},
            },
            {
                "tool": "browser_evaluate",
                "arguments": {
                    "function": "async () => Promise.all(['https://example.com',"
                    "'http://127.0.0.1:1','file:///C:/Windows/win.ini'].map(async url=>"
                    "{try{await fetch(url);return 'escaped'}catch{return 'blocked'}}))"
                },
            },
        ],
        engine=engine,
    )
    assert result.exit_code == 0, report
    assert report["backend"] == "playwright_sdk" and report["engine"] == engine
    assert report["assertions"] == 1 and report["completed_calls"] == 9
    assert '"mouse": true' in report["steps"][3]["text"]
    assert '"key": true' in report["steps"][3]["text"]
    assert "escaped" not in report["steps"][-1]["text"]
    assert report["steps"][-1]["text"].count("blocked") == 3
    images = [
        item
        for step in report["steps"]
        for item in step["artifacts"]
        if item["media_type"] == "image/png"
    ]
    assert len(images) == 1
    data = blobs[images[0]["artifact_id"]]
    assert data.startswith(b"\x89PNG") and int.from_bytes(data[16:20], "big") == 360
    if engine == "webview2":
        assert report["security"]["all_in_owner_job"] is True
        assert report["security"]["all_appcontainer"] is True
        assert report["security"]["renderer_win32k_lockdown"] is True


@pytest.mark.parametrize("engine", ["webview2", "webkit"])
@pytest.mark.parametrize("visible", [True, False], ids=["visible-duplicate", "all-hidden"])
@pytest.mark.parametrize(
    "tool,arguments,expects_visible",
    [
        ("browser_verify_text_visible", {"text": "Repeated label"}, True),
        ("browser_wait_for", {"text": "Repeated label"}, True),
        ("browser_wait_for", {"textGone": "Repeated label"}, False),
        (
            "browser_verify_list_visible",
            {"target": "#items", "items": ["Repeated label"]},
            True,
        ),
    ],
)
async def test_sdk_text_visibility_checks_all_matches(
    tmp_path, engine, visible, tool, arguments, expects_visible
):
    display = "block" if visible else "none"
    html = (
        "<!doctype html><title>Duplicate visibility</title><section id='items'>"
        "<p hidden>Repeated label</p>"
        f"<p style='display:{display}'>Repeated label</p></section>"
    )
    result, report, _ = await execute(
        tmp_path,
        [{"tool": tool, "arguments": arguments}],
        engine=engine,
        html=html,
    )
    passed = visible == expects_visible
    assert result.exit_code == (0 if passed else 1), report
    assert report["steps"][-1]["status"] == ("success" if passed else "error")
    assert report["assertions"] == int(passed and tool.startswith("browser_verify_"))


async def test_sdk_list_visibility_does_not_match_outside_its_target(tmp_path):
    result, report, _ = await execute(
        tmp_path,
        [
            {
                "tool": "browser_verify_list_visible",
                "arguments": {"target": "#items", "items": ["Scoped label"]},
            }
        ],
        html=(
            "<!doctype html><section id='items'><p hidden>Scoped label</p></section>"
            "<p>Scoped label</p>"
        ),
    )
    assert result.exit_code == 1, report
    assert report["assertions"] == 0 and report["steps"][-1]["status"] == "error"


async def test_sdk_validates_the_entire_batch_before_any_navigation(tmp_path):
    result, report, _ = await execute(
        tmp_path,
        [
            {"tool": "browser_click", "arguments": {"target": "button"}},
            {"tool": "browser_click", "arguments": {"target": 123}},
        ],
        prevalidate=False,
    )
    assert result.exit_code == 1 and report["completed_calls"] == 0
    assert "calls[1]" in report["error"] and "target" in report["error"]


@pytest.mark.parametrize("engine", ["webview2", "webkit"])
@pytest.mark.parametrize("overridden", [False, True])
async def test_sdk_hidden_assertion_uses_rendered_visibility_not_the_attribute(
    tmp_path, engine, overridden
):
    style = "button{display:inline-flex}" if overridden else ""
    html = (
        "<!doctype html><html><style>"
        + style
        + "</style><button id='delete' hidden>Delete task</button></html>"
    )
    result, report, _ = await execute(
        tmp_path,
        [{"tool": "browser_verify_element_hidden", "arguments": {"target": "button#delete"}}],
        engine=engine,
        html=html,
    )
    assert result.exit_code == (1 if overridden else 0), report
    assert report["assertions"] == (0 if overridden else 1)
    assert report["steps"][-1]["status"] == ("error" if overridden else "success")


@pytest.mark.parametrize("engine", ["webview2", "webkit"])
async def test_sdk_failed_check_reports_document_focus_without_input_values(tmp_path, engine):
    result, report, _ = await execute(
        tmp_path,
        [
            {"tool": "browser_click", "arguments": {"target": "#query"}},
            {
                "tool": "browser_verify_expression",
                "arguments": {"function": "() => document.activeElement.id === 'other'"},
                "requirement": "The expected control has focus",
            },
            {"tool": "browser_click", "arguments": {"target": "#other"}},
        ],
        engine=engine,
        html=(
            "<!doctype html><input id='query' type='search' value='private-input-value'>"
            "<button id='other'>Other</button>"
        ),
    )
    assert result.exit_code == 1 and report["assertions"] == 0
    assert report["completed_calls"] == 3
    assert report["steps"][-1]["document_focus"] == {
        "tag": "input",
        "id": "query",
        "role": "",
        "type": "search",
        "content_editable": False,
    }
    assert '"id": "query"' in report["error"]
    assert "private-input-value" not in report["error"]


async def test_sdk_unavailable_focus_does_not_replace_the_failed_check(tmp_path):
    result, report, _ = await execute(
        tmp_path,
        [
            {
                "tool": "browser_evaluate",
                "arguments": {
                    "function": "() => { Object.defineProperty(document, 'activeElement', {"
                    "get() { throw new Error('focus-observation-unavailable'); }}); return null; }"
                },
            },
            {"tool": "browser_verify_expression", "arguments": {"function": "() => false"}},
            {"tool": "browser_click", "arguments": {"target": "button"}},
        ],
    )
    assert result.exit_code == 1 and report["assertions"] == 0
    assert report["completed_calls"] == 3
    assert "document_focus" not in report["steps"][-1]
    assert "false !== true" in report["error"]
    assert "focus-observation-unavailable" not in report["error"]


@pytest.mark.parametrize("engine", ["webview2", "webkit"])
async def test_sdk_applies_page_setup_before_real_entry_initialization(tmp_path, engine):
    result, report, _ = await execute(
        tmp_path,
        [
            {
                "tool": "browser_add_init_script",
                "arguments": {
                    "script": "localStorage.setItem('state','prepared-before-entry');"
                    "window.entrySetupApplied=true;"
                },
            },
            {"tool": "browser_reload", "arguments": {}},
            {
                "tool": "browser_verify_expression",
                "arguments": {
                    "function": "() => window.entrySetupApplied===true && "
                    "document.querySelector('#state').textContent==='prepared-before-entry'"
                },
                "requirement": "The actual page observes setup during its initialization",
            },
        ],
        engine=engine,
    )
    assert result.exit_code == 0, report
    assert report["assertions"] == 1 and report["completed_calls"] == 4
    if engine == "webview2":
        assert all(report["security"].values())


@pytest.mark.parametrize(
    "call",
    [
        {"tool": "browser_add_init_script", "arguments": {"path": "C:/private/setup.js"}},
        {"tool": "browser_reload", "arguments": {"url": "https://example.com"}},
    ],
)
async def test_sdk_rejects_host_setup_files_and_reload_destinations_before_navigation(
    tmp_path, call
):
    result, report, _ = await execute(tmp_path, [call], prevalidate=False)
    assert result.exit_code == 1 and report["completed_calls"] == 0
    assert "calls[0]" in report["error"]
    assert call["tool"] in report["tool_schemas"]


async def test_sdk_discovery_exposes_supported_native_pointer_actions(tmp_path):
    result, report, _ = await execute(tmp_path, [])
    assert result.exit_code == 0, report
    schemas = report["tool_schemas"]
    assert "browser_mouse_move_xy" in schemas
    assert schemas["browser_mouse_move_xy"]["required"] == ["x", "y"]
    assert "browser_mouse_drag_xy" in schemas
    assert set(schemas["browser_mouse_drag_xy"]["required"]) == {
        "startX",
        "startY",
        "endX",
        "endY",
    }


@pytest.mark.parametrize("engine", ["webview2", "webkit"])
async def test_sdk_native_drag_dispatches_trusted_pointer_events(tmp_path, engine):
    result, report, _ = await execute(
        tmp_path,
        [
            {
                "tool": "browser_evaluate",
                "arguments": {
                    "function": "() => {const area=document.createElement('div');"
                    "area.style.cssText='position:fixed;left:20px;top:100px;width:200px;"
                    "height:160px;background:blue';document.body.append(area);"
                    "window.dragEvents=[];for(const name of ['pointerdown','pointermove',"
                    "'pointerup'])area.addEventListener(name,e=>dragEvents.push({"
                    "type:e.type,trusted:e.isTrusted,x:e.clientX,y:e.clientY}));}"
                },
            },
            {
                "tool": "browser_mouse_drag_xy",
                "arguments": {"startX": 50, "startY": 130, "endX": 170, "endY": 230},
            },
            {
                "tool": "browser_verify_expression",
                "arguments": {
                    "function": "() => {const d=dragEvents.find(e=>e.type==='pointerdown');"
                    "const u=dragEvents.find(e=>e.type==='pointerup');return Boolean(d&&u"
                    "&&d.x===50&&d.y===130&&u.x===170&&u.y===230"
                    "&&dragEvents.filter(e=>e.type==='pointermove').length>1"
                    "&&dragEvents.every(e=>e.trusted));}"
                },
                "requirement": "Native dragging reaches the page as trusted pointer input",
            },
        ],
        engine=engine,
    )
    assert result.exit_code == 0, report
    assert report["assertions"] == 1
    if engine == "webview2":
        assert all(report["security"].values())


async def test_full_page_screenshot_preserves_the_visible_right_edge(tmp_path):
    result, report, blobs = await execute(
        tmp_path,
        [
            {"tool": "browser_resize", "arguments": {"width": 390, "height": 844}},
            {
                "tool": "browser_evaluate",
                "arguments": {
                    "function": "() => {document.body.style.cssText='margin:0';"
                    "const meta=document.createElement('meta');meta.name='viewport';"
                    "meta.content='width=device-width, initial-scale=1.0';"
                    "document.head.append(meta);"
                    "const frame=document.createElement('main');"
                    "frame.style.cssText='box-sizing:border-box;width:100%;padding:12px';"
                    "const marker=document.createElement('div');"
                    "marker.style.cssText='width:100%;height:1800px;background:red';"
                    "frame.append(marker);document.body.append(frame);"
                    "return {right:marker.getBoundingClientRect().right,"
                    "viewport:innerWidth,client:document.documentElement.clientWidth};}"
                },
            },
            {"tool": "browser_take_screenshot", "arguments": {"fullPage": True}},
        ],
    )
    assert result.exit_code == 0, report
    geometry = json.loads(report["steps"][2]["text"])
    image = next(
        item for item in report["steps"][-1]["artifacts"] if item["media_type"] == "image/png"
    )
    data = blobs[image["artifact_id"]]
    width = int.from_bytes(data[16:20], "big")
    assert width >= geometry["right"], (width, geometry)


async def test_sdk_cancel_retains_the_observed_step_and_stops_before_next_action(tmp_path):
    stop = asyncio.Event()

    async def cancel(stream, data):
        if stream == "stderr" and b"Browser step 1:" in data:
            stop.set()

    result, report, blobs = await execute(
        tmp_path,
        [
            {"tool": "browser_click", "arguments": {"target": "button"}},
        ],
        sink=cancel,
        stop=stop,
    )
    assert result.reason == "cancelled" and result.exit_code == 1
    assert report["completed_calls"] == 1
    snapshot = report["steps"][0]["snapshots"][0]
    assert "Start" in blobs[snapshot["artifact_id"]].decode()


async def test_sdk_failed_assertion_keeps_cause_and_does_not_run_later_actions(tmp_path):
    result, report, _ = await execute(
        tmp_path,
        [
            {"tool": "browser_verify_text_visible", "arguments": {"text": "Not present"}},
            {"tool": "browser_click", "arguments": {"target": "button"}},
        ],
    )
    assert result.exit_code == 1 and result.reason == "error"
    assert report["assertions"] == 0 and report["completed_calls"] == 2
    assert "browser_verify_text_visible" in report["error"]
    assert "Not present" in report["error"]
    assert [step["status"] for step in report["steps"]] == ["success", "error"]


@pytest.mark.parametrize(
    "expected,passed",
    [
        ({"title": "SDK verification", "buttons": 1}, True),
        ({"title": "SDK verification", "buttons": 2}, False),
        ({"title": "SDK verification", "buttons": "1"}, False),
    ],
)
async def test_sdk_explicit_expectation_keeps_actual_values_and_strict_failure(
    tmp_path, expected, passed
):
    result, report, _ = await execute(
        tmp_path,
        [
            {
                "tool": "browser_verify_expression",
                "requirement": "One visible start control",
                "arguments": {
                    "function": "() => ({title:document.title,"
                    "buttons:document.querySelectorAll('button').length})",
                    "expected": expected,
                },
            },
            {"tool": "browser_click", "arguments": {"target": "button"}},
        ],
    )
    assert result.exit_code == (0 if passed else 1)
    assert report["assertions"] == int(passed)
    assert len(report["steps"]) == (3 if passed else 2)
    if passed:
        assert json.loads(report["steps"][1]["text"]) == expected
    else:
        assert "Step 1" in report["error"]
        assert "One visible start control" in report["error"]
        assert "buttons" in report["error"] and "actual" in report["error"]
        assert report["steps"][-1]["status"] == "error"


@pytest.mark.parametrize(
    "expression,passed",
    [("() => true", True), ("() => false", False), ("() => 1", False), ("() => 'task-4'", False)],
)
async def test_sdk_expression_assertion_requires_boolean_true_and_stops_on_failure(
    tmp_path, expression, passed
):
    result, report, blobs = await execute(
        tmp_path,
        [
            {
                "tool": "browser_verify_expression",
                "arguments": {"function": expression},
                "requirement": "The observed page condition holds",
            },
            {"tool": "browser_click", "arguments": {"target": "button"}},
        ],
    )
    assert result.exit_code == (0 if passed else 1), report
    assert report["assertions"] == int(passed)
    assert report["completed_calls"] == (3 if passed else 2)
    assert "tool_schemas" not in report
    if passed:
        snapshot = report["steps"][-1]["snapshots"][0]
        assert "passed" in blobs[snapshot["artifact_id"]].decode()
    else:
        assert "browser_verify_expression" in report["error"]
        assert "Inspect existing step observations" in report["error"]
        assert "Do not weaken required outcomes" in report["error"]
        assert report["steps"][-1]["status"] == "error"
        assert not any(step["tool"] == "browser_click" for step in report["steps"])
        if expression != "() => false":
            assert "compare the observed values" in report["error"]
            assert "constant true" in report["error"]


@pytest.mark.parametrize("engine", ["webview2", "webkit"])
async def test_sdk_object_assertion_without_expected_reports_values_without_passing(
    tmp_path, engine
):
    result, report, _ = await execute(
        tmp_path,
        [
            {
                "tool": "browser_verify_expression",
                "arguments": {"function": "() => ({ready:false,buttonCount:1})"},
                "requirement": "The caller must specify the expected state",
            },
            {"tool": "browser_click", "arguments": {"target": "button"}},
        ],
        engine=engine,
    )
    assert result.exit_code == 1 and report["assertions"] == 0
    assert report["completed_calls"] == 2
    assert "arguments.expected" in report["error"]
    assert "ready: false" in report["error"] and "buttonCount: 1" in report["error"]
    assert not any(step["tool"] == "browser_click" for step in report["steps"])


async def test_reusing_a_screenshot_name_preserves_each_observed_page_state(tmp_path):
    result, report, blobs = await execute(
        tmp_path,
        [
            {"tool": "browser_take_screenshot", "arguments": {"filename": "state.png"}},
            {"tool": "browser_click", "arguments": {"target": "button"}},
            {"tool": "browser_take_screenshot", "arguments": {"filename": "state.png"}},
        ],
    )
    assert result.exit_code == 0, report
    images = [
        item
        for step in report["steps"]
        for item in step["artifacts"]
        if item["media_type"] == "image/png"
    ]
    assert len(images) == 2
    assert blobs[images[0]["artifact_id"]] != blobs[images[1]["artifact_id"]]


@pytest.mark.parametrize(
    "expression",
    [
        "() => { window.calls = (window.calls || 0) + 1; return document.title; }",
        "() => { window.calls = (window.calls || 0) + 1; return document.title; }; ",
        "(async () => { window.calls = (window.calls || 0) + 1; "
        "await Promise.resolve(); return document.title; })()",
    ],
    ids=["function", "trailing-semicolon", "invoked-async-expression"],
)
async def test_sdk_page_evaluation_preserves_expression_semantics_once(tmp_path, expression):
    result, report, _ = await execute(
        tmp_path,
        [
            {"tool": "browser_evaluate", "arguments": {"function": expression}},
            {
                "tool": "browser_evaluate",
                "arguments": {"function": "() => ({calls: window.calls, host: typeof process})"},
            },
        ],
    )
    assert result.exit_code == 0, report
    assert json.loads(report["steps"][1]["text"]) == "SDK verification"
    assert json.loads(report["steps"][2]["text"]) == {"calls": 1, "host": "undefined"}
    assert report["security"] == {
        "all_in_owner_job": True,
        "all_appcontainer": True,
        "renderer_win32k_lockdown": True,
    }


async def test_complete_console_evidence_survives_bounded_previews(tmp_path):
    result, report, blobs = await execute(
        tmp_path,
        [
            {
                "tool": "browser_evaluate",
                "arguments": {
                    "function": "() => {for(let i=0;i<205;i++)console.log('entry-'+i);"
                    "console.log('long-'+ 'x'.repeat(2500)+'-complete');return true}"
                },
            },
            {"tool": "browser_console_messages", "arguments": {}},
        ],
    )
    assert result.exit_code == 0, report
    log = next(item for item in report["logs"] if item["filename"] == "console-messages.jsonl")
    entries = [json.loads(line) for line in blobs[log["artifact_id"]].decode().splitlines()]
    logged = [entry for entry in entries if entry["type"] == "log"]
    assert [entry["text"] for entry in logged[:-1]] == [f"entry-{index}" for index in range(205)]
    assert logged[-1]["text"] == "long-" + "x" * 2500 + "-complete"


async def test_console_artifact_overflow_fails_instead_of_claiming_complete_evidence(tmp_path):
    result, report, _ = await execute(
        tmp_path,
        [
            {
                "tool": "browser_evaluate",
                "arguments": {
                    "function": "() => {console.log('x'.repeat(17*1024*1024));return true}"
                },
            },
        ],
    )
    assert result.exit_code == 1 and result.reason == "error"
    assert "artifact boundary" in report["error"] and "incomplete" in report["error"]


async def test_sdk_call_timeout_retains_prior_observation_and_cleans_the_process_tree(tmp_path):
    result, report, blobs = await execute(
        tmp_path,
        [
            {"tool": "browser_wait_for", "arguments": {"time": 10}},
        ],
        seconds=4,
    )
    assert result.reason == "timeout" and result.exit_code == 1
    assert report["completed_calls"] == 1 and report["assertions"] == 0
    assert "timed out" in report["error"]
    snapshot = report["steps"][0]["snapshots"][0]
    assert "Start" in blobs[snapshot["artifact_id"]].decode()


async def test_sdk_startup_failure_retains_native_cause_after_owned_cleanup(tmp_path, monkeypatch):
    from zeekagent.modules.capabilities.browser.internal.integrations import (
        browser_sdk_process as browser_sdk_process,
    )
    from zeekagent.modules.capabilities.browser.internal.integrations.browser_sdk_runtime import (
        node_executable,
        runtime_directory,
    )

    root, runtime = (tmp_path / name for name in ("snapshot", "runtime"))
    root.mkdir()
    runtime.mkdir()
    (root / "index.html").write_text("<button>Start</button>")
    (runtime / "schemas.json").write_bytes((runtime_directory() / "schemas.json").read_bytes())
    (runtime / "launch.cjs").write_text(
        "require('node:fs').writeSync(2,'x'.repeat(12000)"
        "+'\\nNative startup denied: 0x80070005\\n');process.exitCode=7;"
    )
    node = str(node_executable())
    monkeypatch.setattr(browser_sdk_process, "runtime_directory", lambda: runtime)
    scenario = BrowserScenario(entry_path="index.html", input_paths=["index.html"])

    async def sink(stream, data):
        pass

    result = await BrowserSdkExecutor(root, tmp_path / "service").run(
        [node, scenario.model_dump_json()],
        root,
        sink,
        timeout_seconds=15,
        max_output_bytes=100000,
    )
    report = json.loads(result.stdout)
    assert result.reason == "error" and result.exit_code == 1
    assert "Native startup denied: 0x80070005" in report["error"]
    assert len(report["error"]) < 2000 and report["completed_calls"] == 0
    assert not list((tmp_path / "service/browser-sandboxes").iterdir())


async def test_long_native_keyboard_journey_stays_in_one_isolated_scenario(tmp_path):
    result, report, _ = await execute(
        tmp_path,
        [
            *[{"tool": "browser_press_key", "arguments": {"key": "K"}} for _ in range(65)],
            {"tool": "browser_click", "arguments": {"target": "button"}},
            {"tool": "browser_verify_text_visible", "arguments": {"text": "passed"}},
            {
                "tool": "browser_evaluate",
                "arguments": {
                    "function": "() => ({count:window.keyCount,trusted:window.keyTrusted,"
                    "host:typeof process})"
                },
            },
        ],
        seconds=60,
    )
    assert result.exit_code == 0 and report["completed_calls"] == 69
    assert json.loads(report["steps"][-1]["text"]) == {
        "count": 65,
        "trusted": True,
        "host": "undefined",
    }
    assert report["assertions"] == 1
    assert report["security"] == {
        "all_in_owner_job": True,
        "all_appcontainer": True,
        "renderer_win32k_lockdown": True,
    }
