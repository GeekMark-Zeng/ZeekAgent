"""Check the lifetime of real browser partitions independently of the paired Studio process."""

import asyncio
import json
import os
import sys

import pytest

from tests.integrations.test_electron_browser_preparation import browser_workspace

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("STUDIO_LIVE_RUNTIME") != "1",
    reason="Requires desktop Chromium and Windows native window ownership",
)


def owned_sources(studio):
    import win32con
    import win32gui
    import win32process

    sources = []

    def collect(hwnd, _):
        if win32gui.GetWindow(hwnd, win32con.GW_OWNER) == studio["handle"]:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid != studio["pid"]:
                sources.append((hwnd, pid))

    win32gui.EnumWindows(collect, None)
    return sources


def physical_window_bounds(studio, source):
    import ctypes

    import win32gui

    set_context = ctypes.WinDLL("user32", use_last_error=True).SetThreadDpiAwarenessContext
    set_context.argtypes, set_context.restype = [ctypes.c_void_p], ctypes.c_void_p
    previous = set_context(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
    if not previous:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return win32gui.ClientToScreen(studio, (0, 0)), win32gui.GetWindowRect(source)
    finally:
        if not set_context(previous):
            raise ctypes.WinError(ctypes.get_last_error())


def preview_commands(root):
    serial = 0

    async def command(action, session="catalog"):
        nonlocal serial
        serial += 1
        pending = root / "preview-command.tmp"
        pending.write_text(json.dumps({"serial": serial, "action": action, "session": session}))
        pending.replace(root / f"preview-command-{serial}.json")
        result = root / f"preview-result-{serial}.json"
        async with asyncio.timeout(2):
            while True:
                try:
                    return json.loads(result.read_bytes())
                except (FileNotFoundError, PermissionError):
                    # Windows may report a sharing violation while the publisher closes the file.
                    await asyncio.sleep(0.01)

    return command


async def test_service_owned_capability_probe_enables_the_following_workspace_browser_tool(
    tmp_path,
):
    from zeekagent.modules.capabilities.browser.api.browser_sdk_capability import probe_browser_sdk

    async with browser_workspace(tmp_path, isolated_pages=True) as (host, verify, _, journal):
        await probe_browser_sdk(tmp_path / "preflight", host)
        result = await verify("packing")
        assert result.exit_code == 0 and json.loads(result.stdout)["assertions"] == 1
        assert [entry["kind"] for entry in journal].count("done") == 1 and not host.jobs


async def test_hidden_browser_worker_continues_real_animation_frames_during_click_verification(
    tmp_path,
):
    import win32con
    import win32gui

    sampling = asyncio.Event()

    async def observe_sample(entry):
        if entry["kind"] == "intent" and entry["index"] == 2:
            sampling.set()

    async with browser_workspace(tmp_path, checkpoint=observe_sample, isolated_pages=True) as (
        _,
        verify,
        root,
        _,
    ):
        (tmp_path / "snapshot/index.html").write_text(
            '<button onclick="localStorage.saved=String(++window.clicks)">Pack</button>'
            "<canvas></canvas>"
            "<script>window.clicks=0;window.paintCount=0;function paint(){window.paintCount++;"
            'document.querySelector("canvas").getContext("2d").fillRect(window.paintCount%30,0,1,1);'
            "requestAnimationFrame(paint)}paint()</script>"
        )
        sample = """async () => {
            const before=window.paintCount;
            await new Promise(resolve => setTimeout(resolve,400));
            return {before,after:window.paintCount,clicks:window.clicks,saved:localStorage.saved};
        }"""

        def draws_with(clicks):
            return {
                "tool": "browser_verify_expression",
                "arguments": {
                    "function": (
                        "async()=>{for(let i=0;i<3;i++){const before=window.paintCount;"
                        "await new Promise(r=>setTimeout(r,250));"
                        "if(window.paintCount-before<2)return false;}"
                        f"return window.clicks==={clicks} && localStorage.saved==='1'}}"
                    )
                },
            }

        calls = [
            {"tool": "browser_click", "arguments": {"target": "button"}},
            {"tool": "browser_evaluate", "arguments": {"function": sample}},
            draws_with(1),
            {"tool": "browser_reload", "arguments": {}},
            draws_with(0),
        ]
        running = asyncio.create_task(verify("packing", calls=calls))
        try:
            await asyncio.wait_for(sampling.wait(), 6)
            studio = json.loads((root / "studio-window.json").read_text())
            [(source, _)] = owned_sources(studio)
            async with asyncio.timeout(1):
                while not win32gui.IsWindowVisible(source):  # noqa: ASYNC110
                    await asyncio.sleep(0.01)
            _, alpha, flags = win32gui.GetLayeredWindowAttributes(source)
            assert flags & win32con.LWA_ALPHA and alpha == 0
            assert win32gui.GetWindowLong(source, win32con.GWL_EXSTYLE) & win32con.WS_EX_TRANSPARENT
            assert win32gui.GetForegroundWindow() != source
        finally:
            result = await running
        report = json.loads(result.stdout)
        assert result.exit_code == 0 and report["assertions"] == 2, [
            step["text"] for step in report["steps"]
        ]


async def test_drained_verification_exits_with_its_partition_while_studio_remains_paired(tmp_path):
    import win32api
    import win32con
    import win32event
    import win32gui

    ready, release = asyncio.Event(), asyncio.Event()

    async def hold_first_page(checkpoint):
        if checkpoint["kind"] == "ready" and not ready.is_set():
            ready.set()
            await release.wait()

    async with browser_workspace(tmp_path, checkpoint=hold_first_page, isolated_pages=True) as (
        host,
        verify,
        root,
        journal,
    ):
        epoch = host.epoch
        first = asyncio.create_task(verify("catalog"))
        admitted = asyncio.create_task(ready.wait())
        process = None
        try:
            await asyncio.wait((admitted, first), timeout=7, return_when=asyncio.FIRST_COMPLETED)
            assert ready.is_set(), (
                first.result().stdout if first.done() else "Browser worker did not become ready."
            )
            studio = json.loads((root / "studio-window.json").read_text())
            sources = owned_sources(studio)
            assert len(sources) == 1, (
                "The original page must live in a disposable process owned by this Studio."
            )
            hwnd, pid = sources[0]
            assert not win32gui.IsWindowVisible(hwnd)
            process = win32api.OpenProcess(win32con.SYNCHRONIZE, False, pid)
            other = await verify("packing")
            assert other.exit_code == 0 and json.loads(other.stdout)["assertions"] == 1
            assert win32event.WaitForSingleObject(process, 0) == win32event.WAIT_TIMEOUT
            release.set()
            result = await first
            assert (
                result.exit_code == 0 and json.loads(result.stdout)["security"]["isolated_session"]
            )
            exited = await asyncio.to_thread(win32event.WaitForSingleObject, process, 3000)
            assert exited == win32event.WAIT_OBJECT_0, (
                "The completed native partition still has a live owner."
            )
            assert host.epoch == epoch and host.listening and not host.jobs
            assert [entry["kind"] for entry in journal].count("done") == 2
        finally:
            release.set()
            admitted.cancel()
            await asyncio.gather(first, admitted, return_exceptions=True)
            if process:
                process.Close()
    cleanup = json.loads((root / "before-shutdown.json").read_text())
    assert cleanup["openedPages"] == cleanup["extraPages"] == 0
    assert list((root / "scratch").iterdir()) == []


@pytest.mark.parametrize("device_scale", [None, 1.25, 1.5])
async def test_original_worker_window_tracks_the_zoomed_panel_and_manual_step_boundary(
    tmp_path, device_scale
):
    import win32gui

    viewing, release = asyncio.Event(), asyncio.Event()

    async def hold_page(entry):
        if entry["kind"] == "intent" and entry["index"] == 1:
            viewing.set()
            await release.wait()

    async with browser_workspace(
        tmp_path, checkpoint=hold_page, isolated_pages=True, device_scale=device_scale
    ) as (
        _,
        verify,
        root,
        _,
    ):
        running = asyncio.create_task(verify("catalog"))
        command = preview_commands(root)

        try:
            await asyncio.wait_for(viewing.wait(), 6)
            studio = json.loads((root / "studio-window.json").read_text())
            [(hwnd, pid)] = owned_sources(studio)
            assert not win32gui.IsWindowVisible(hwnd)
            shown = await command("show")
            assert shown["url"].endswith("/index.html") and shown["control"] == "automatic"
            assert win32gui.IsWindowVisible(hwnd)
            (left, top), (x, y, right, bottom) = physical_window_bounds(studio["handle"], hwnd)
            scale = studio["displayScale"]
            if device_scale:
                assert scale == device_scale
            if scale == 1:
                assert (x - left, y - top, right - x, bottom - y) == (43, 53, 360, 240)
            expected = shown["expectedScreenBounds"]
            assert (x, y, right - x, bottom - y) == tuple(
                expected[k] for k in ("x", "y", "width", "height")
            )
            await command("inspect")
            release.set()
            async with asyncio.timeout(2):
                while (await command("state"))["control"] != "manual":  # noqa: ASYNC110
                    await asyncio.sleep(0.01)
            await command("hide")
            assert not win32gui.IsWindowVisible(hwnd)
            restored = await command("show")
            assert owned_sources(studio) == [(hwnd, pid)] and win32gui.IsWindowVisible(hwnd)
            assert restored["id"] == shown["id"] and restored["control"] == "manual"
            assert restored["viewport"] == {"width": 1280, "height": 720}
            await command("finish")
            result = await running
            assert (
                result.exit_code == 1
                and "fresh automatic verification" in json.loads(result.stdout)["error"]
            )
        finally:
            release.set()
            await asyncio.gather(running, return_exceptions=True)


async def test_dead_worker_preserves_the_original_pending_step_and_a_sibling_completes(tmp_path):
    import win32api
    import win32con

    intent, release = asyncio.Event(), asyncio.Event()

    async def hold_intent(entry):
        if entry["kind"] == "intent" and not intent.is_set():
            intent.set()
            await release.wait()

    async with browser_workspace(tmp_path, checkpoint=hold_intent, isolated_pages=True) as (
        host,
        verify,
        root,
        journal,
    ):
        first = asyncio.create_task(verify("catalog"))
        try:
            await asyncio.wait_for(intent.wait(), 6)
            studio = json.loads((root / "studio-window.json").read_text())
            [(_, pid)] = owned_sources(studio)
            process = win32api.OpenProcess(win32con.PROCESS_TERMINATE, False, pid)
            try:
                win32api.TerminateProcess(process, 125)
            finally:
                process.Close()
            assert (await verify("packing")).exit_code == 0
            release.set()
            with pytest.raises(OSError, match="verification process exited.*reconcile"):
                await first
            assert [entry["kind"] for entry in journal].count("step") == 2
            assert [entry["kind"] for entry in journal].count("done") == 1
            assert host.listening and not host.jobs
        finally:
            release.set()
            await asyncio.gather(first, return_exceptions=True)


async def test_switching_from_a_stalled_original_releases_only_that_worker(tmp_path):
    import win32gui

    entered, release = asyncio.Semaphore(0), asyncio.Event()

    async def hold_check(entry):
        if entry["kind"] == "intent" and entry["index"] == 1:
            entered.release()
            await release.wait()

    async with browser_workspace(tmp_path, checkpoint=hold_check, isolated_pages=True) as (
        host,
        verify,
        root,
        _,
    ):
        (root / "exercise-stalled-worker").touch()
        first = asyncio.create_task(verify("catalog"))
        pending = [first]
        command = preview_commands(root)
        try:
            await asyncio.wait_for(entered.acquire(), 5)
            studio = json.loads((root / "studio-window.json").read_text())
            await command("show")
            [(source, pid)] = owned_sources(studio)
            other = asyncio.create_task(verify("packing"))
            pending.append(other)
            await asyncio.wait_for(entered.acquire(), 5)
            stall = root / f"stall-source-{pid}"
            stall.touch()
            async with asyncio.timeout(2):
                while not stall.with_suffix(".observed").exists():  # noqa: ASYNC110
                    await asyncio.sleep(0.01)
            shown = await command("show", "packing")
            assert shown["session_id"] == "packing" and not win32gui.IsWindow(source)
            [(remaining, sibling)] = owned_sources(studio)
            assert sibling != pid and win32gui.IsWindowVisible(remaining)
            release.set()
            with pytest.raises(OSError, match="reconcile"):
                await first
            assert (await other).exit_code == 0 and host.listening
        finally:
            release.set()
            await asyncio.gather(*pending, return_exceptions=True)


async def test_restarted_studio_reclaims_only_the_dead_owners_private_profile(
    tmp_path, monkeypatch
):
    import win32api
    import win32con
    import win32event

    scratch = tmp_path / "browser-previews"
    scratch.mkdir()
    monkeypatch.setenv("STUDIO_TEST_BROWSER_SCRATCH", str(scratch))
    unrelated = scratch / "worker-unrelated"
    unrelated.mkdir()
    note = unrelated / "keep.txt"
    note.write_text("Preserve this directory.")
    first_root, next_root = tmp_path / "first", tmp_path / "replacement"
    first_root.mkdir()
    next_root.mkdir()
    intent, release = asyncio.Event(), asyncio.Event()

    async def hold_page(entry):
        if entry["kind"] == "intent" and not intent.is_set():
            intent.set()
            await release.wait()

    async with browser_workspace(
        first_root, isolated_pages=True, checkpoint=hold_page, observe_resources=False
    ) as (_, verify_first, first_host, _):
        running = asyncio.create_task(verify_first("packing"))
        try:
            await asyncio.wait_for(intent.wait(), 6)
            studio = json.loads((first_host / "studio-window.json").read_text())
            [(_, worker_pid)] = owned_sources(studio)
            [original] = [p for p in scratch.iterdir() if (p / "profile").is_dir()]
            worker = win32api.OpenProcess(win32con.SYNCHRONIZE, False, worker_pid)
            owner = win32api.OpenProcess(win32con.PROCESS_TERMINATE, False, studio["pid"])
            try:
                # Starting a second owner must not invalidate an in-flight profile.
                async with browser_workspace(
                    next_root, isolated_pages=True, observe_resources=False
                ) as (_, other, _, _):
                    assert (await other("catalog")).exit_code == 0
                    assert (original / "profile").is_dir()
                    assert win32event.WaitForSingleObject(worker, 0) == win32event.WAIT_TIMEOUT
                    win32api.TerminateProcess(owner, 125)
                    exited = await asyncio.to_thread(win32event.WaitForSingleObject, worker, 3000)
                    assert exited == win32event.WAIT_OBJECT_0
            finally:
                worker.Close()
                owner.Close()
        finally:
            release.set()
            await asyncio.gather(running, return_exceptions=True)

    recovered_root = tmp_path / "recovered"
    recovered_root.mkdir()
    async with browser_workspace(recovered_root, isolated_pages=True, observe_resources=False) as (
        _,
        verify_new,
        _,
        _,
    ):
        assert (await verify_new("catalog")).exit_code == 0
        assert not original.exists(), (
            "The crashed Studio's private Chromium profile survived recovery."
        )
    assert list(scratch.iterdir()) == [unrelated]
    assert note.read_text() == "Preserve this directory."


async def test_workspace_browser_can_capture_an_original_image_with_a_long_profile_path(
    tmp_path, monkeypatch
):
    scratch = tmp_path / "browser-previews"
    while len(str(scratch)) < 210:
        scratch /= "previous-workspace-profile"
    monkeypatch.setenv("STUDIO_TEST_BROWSER_SCRATCH", str(scratch))
    captures = {}

    async def publish(data, media_type, name):
        if media_type == "image/png":
            captures[name] = data
        return {"artifact_id": name, "media_type": media_type}

    async with browser_workspace(tmp_path, isolated_pages=True, observe_resources=False) as (
        _,
        verify,
        _,
        _,
    ):
        result = await verify(
            "catalog",
            calls=[
                {"tool": "browser_verify_text_visible", "arguments": {"text": "Packing verified"}},
                {
                    "tool": "browser_take_screenshot",
                    "arguments": {"type": "png", "filename": "packing.png"},
                },
            ],
            publish=publish,
        )
        report = json.loads(result.stdout)
        assert result.exit_code == 0 and report["assertions"] == 1, report.get("error")
        [image] = [
            item for item in report["steps"][-1]["artifacts"] if item["media_type"] == "image/png"
        ]
        assert captures[image["artifact_id"]].startswith(b"\x89PNG\r\n\x1a\n")
