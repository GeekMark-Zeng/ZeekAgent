"""Exercise a failed browser claim and a later workspace verification in the same Electron host."""

import asyncio
import json
import os
import secrets
import sys
from contextlib import asynccontextmanager
from time import monotonic, perf_counter

import pytest

from tests.api.hyperagent_paired_browser import (
    browser_process,
    browser_server,
    loopback_listener,
    paired_browser,
)
from zeekagent.config import AppSettings
from zeekagent.modules.capabilities.browser.api.desktop_executor import DesktopBrowserExecutor
from zeekagent.modules.service.bootstrap import create_app

pytestmark = pytest.mark.skipif(
    sys.platform != "win32" or os.environ.get("STUDIO_LIVE_RUNTIME") != "1",
    reason="Requires the installed desktop Chromium host",
)


async def test_restarted_electron_verifies_a_new_workspace_while_old_checkpoint_is_settling(
    tmp_path,
):
    checkpoint, release = asyncio.Event(), asyncio.Event()
    secret = secrets.token_hex(32)
    first, second = tmp_path / "catalog", tmp_path / "packing"
    for root in (first, second):
        root.mkdir()
        (root / "index.html").write_text(f"<p>{root.name} verified</p>", encoding="utf-8")
    journal, replacement_journal = [], []

    async def persist(stream, data):
        entry = json.loads(data)
        if entry["kind"] == "intent":
            checkpoint.set()
            await release.wait()
        journal.append(entry["kind"])

    async def accept(stream, data):
        if stream == "stderr":
            replacement_journal.append(json.loads(data)["kind"])

    async def verify(host, root, sink):
        scenario = dict(
            engine="chromium",
            entry_path="index.html",
            input_paths=["index.html"],
            calls=[
                dict(
                    tool="browser_verify_text_visible", arguments={"text": f"{root.name} verified"}
                )
            ],
        )
        owner = dict(session_id=root.name, run_id=root.name, generation=1, operation_id=root.name)
        return await DesktopBrowserExecutor(root, host, lambda: owner, None).run(
            [json.dumps(scenario)], root, sink, timeout_seconds=15, max_output_bytes=100000
        )

    with loopback_listener() as listener:
        app = create_app(
            AppSettings(data_dir=tmp_path / "service", port=listener.getsockname()[1]),
            browser_host_secret=secret,
        )
        host_dir = tmp_path / "original-host"
        async with (
            app.router.lifespan_context(app),
            browser_server(app, listener) as port,
            browser_process(app, host_dir, secret, port, background=True) as original,
        ):
            host = app.state.browser_host
            old_epoch = host.epoch
            old = asyncio.create_task(verify(host, first, persist))
            try:
                await asyncio.wait_for(checkpoint.wait(), 5)
                (host_dir / "result.json").write_text("[]")
                await asyncio.wait_for(original.wait(), 5)
                assert original.returncode == 0 and not old.done()
                async with browser_process(
                    app,
                    tmp_path / "replacement-host",
                    secret,
                    port,
                    background=True,
                    compiled_host=host_dir / "browser.cjs",
                ):
                    assert host.epoch and host.epoch != old_epoch
                    result = await verify(host, second, accept)
                    report = json.loads(result.stdout)
                    assert result.exit_code == 0 and report["assertions"] == 1
                    assert report["security"]["isolated_session"] and not old.done()
                    assert [s["status"] for s in report["steps"]] == ["success", "success"]
            finally:
                release.set()
                outcome = (await asyncio.gather(old, return_exceptions=True))[0]
            assert isinstance(outcome, OSError) and "disconnected" in str(outcome)
            assert journal == ["ready", "intent"] and not host.jobs
            assert replacement_journal[0] == "ready" and replacement_journal[-1] == "done"


@asynccontextmanager
async def browser_workspace(tmp_path, *, held_claim=None, configure=None):
    site = tmp_path / "snapshot"
    site.mkdir()
    (site / "index.html").write_text("<h1>Packing verified</h1>", encoding="utf-8")
    root = tmp_path / "paired"
    secret = secrets.token_hex(32)
    journal = []

    async def sink(stream, data):
        if stream == "stderr":
            journal.append(json.loads(data))

    with loopback_listener() as listener:
        app = create_app(
            AppSettings(data_dir=tmp_path / "service", port=listener.getsockname()[1]),
            browser_host_secret=secret,
            start_executor=False,
        )
        if configure:
            configure(app)
        if held_claim:
            claimed, release = held_claim

            @app.middleware("http")
            async def delay_claim(request, call_next):
                response = await call_next(request)
                if request.url.path.endswith("/claims") and not claimed.is_set():
                    claimed.set()
                    await release.wait()
                return response

        async with (
            app.router.lifespan_context(app),
            paired_browser(app, root, secret, listener, background=True, observe_resources=True),
        ):
            host = app.state.browser_host

            async def verify(workspace, stop=None):
                owner = dict(operation_id=workspace, session_id=workspace, run_id=workspace)
                scenario = {
                    "engine": "chromium",
                    "entry_path": "index.html",
                    "input_paths": ["index.html"],
                    "calls": [
                        {
                            "tool": "browser_verify_text_visible",
                            "arguments": {"text": "Packing verified"},
                        }
                    ],
                }
                return await DesktopBrowserExecutor(site, host, lambda: owner, None).run(
                    [json.dumps(scenario)],
                    site,
                    sink,
                    timeout_seconds=10,
                    max_output_bytes=100000,
                    stop=stop,
                )

            try:
                yield host, verify, root, journal
            finally:
                if held_claim:
                    release.set()


@pytest.mark.parametrize("obstacle", ["scratch", "closed-page"])
async def test_failed_preparation_reaches_its_caller_and_next_workspace_can_verify(
    tmp_path, obstacle
):
    async with browser_workspace(tmp_path) as (host, verify, root, journal):
        original_epoch = host.epoch
        scratch = root / "scratch"
        if obstacle == "scratch":
            scratch.write_text("An existing file occupies this directory.", encoding="utf-8")
        else:
            (root / "interrupt-first-load").touch()
        started = monotonic()
        failed = await verify("catalog")
        print(f"Preparation failure reached the workspace in {monotonic() - started:.3f}s")
        report = json.loads(failed.stdout)
        assert failed.exit_code == 1 and failed.reason == "error"
        assert "prepare" in report["error"] and str(root) not in report["error"]
        assert (
            report["failure_phase"] == "preparation"
            and report["steps"] == []
            and report["assertions"] == 0
        )
        assert not report.get("security") and not report.get("context_lifecycle")
        assert journal == [
            {"browser_checkpoint": 1, "kind": "fatal", "index": None, "phase": "preparation"}
        ]
        assert not host.jobs
        if obstacle == "scratch":
            assert scratch.is_file()
            scratch.unlink()

        result = await verify("packing")
        report = json.loads(result.stdout)
        assert result.exit_code == 0 and report["assertions"] == 1
        assert [item["tool"] for item in report["steps"]] == [
            "browser_navigate",
            "browser_verify_text_visible",
        ]
        assert report["security"]["isolated_session"] and report["security"]["renderer_sandbox"]
        assert host.epoch == original_epoch and not host.jobs
    assert json.loads((root / "before-shutdown.json").read_text()) == {
        "available": True,
        "error": "",
        "executions": 0,
        "extraPages": 0,
        "openedPages": 2 if obstacle == "scratch" else 4,
        "retainedOwners": 0,
    }
    assert list(scratch.iterdir()) == []


async def test_close_before_claim_reply_prevents_late_chromium_page_creation(tmp_path):
    claimed, release, stop = asyncio.Event(), asyncio.Event(), asyncio.Event()
    async with browser_workspace(tmp_path, held_claim=(claimed, release)) as (
        _,
        verify,
        root,
        journal,
    ):
        cancelled = asyncio.create_task(verify("catalog", stop))
        try:
            await asyncio.wait_for(claimed.wait(), 5)
            stop.set()
            with pytest.raises(OSError, match="cancelled"):
                await cancelled
            assert not journal
            # The next availability follows the cancelled claim's close on the same event stream.
            assert (await verify("packing")).exit_code == 0
            release.set()
            assert (await verify("audit")).exit_code == 0
        finally:
            release.set()
            stop.set()
            await asyncio.gather(cancelled, return_exceptions=True)
    snapshot = json.loads((root / "before-shutdown.json").read_text())
    # Each successful workspace opens one page and one input shield.
    assert snapshot["openedPages"] == 4, snapshot
    assert snapshot["extraPages"] == 0 and not snapshot["error"]
    assert snapshot["retainedOwners"] == 0, snapshot


async def test_cancelling_one_verification_releases_only_its_pending_resource_request(tmp_path):
    started = [asyncio.Event(), asyncio.Event()]
    release = [asyncio.Event(), asyncio.Event()]
    disconnected = [asyncio.Event(), asyncio.Event()]
    identifiers = []

    def delay_reads(app):
        @app.middleware("http")
        async def hold(request, call_next):
            path = request.url.path
            if path.endswith("/resources") and request.query_params.get("path") == "index.html":
                identifier = path.split("/")[-2]
                if identifier not in identifiers:
                    index = len(identifiers)
                    identifiers.append(identifier)
                    started[index].set()
                    while not release[index].is_set():
                        if await request.is_disconnected():
                            disconnected[index].set()
                            break
                        await asyncio.sleep(0.01)
            return await call_next(request)

    stop = asyncio.Event()
    async with browser_workspace(tmp_path, configure=delay_reads) as (_, verify, _, _):
        first = asyncio.create_task(verify("catalog", stop))
        second = None
        try:
            await asyncio.wait_for(started[0].wait(), 5)
            second = asyncio.create_task(verify("packing"))
            await asyncio.wait_for(started[1].wait(), 5)
            cancelled_at = perf_counter()
            stop.set()
            with pytest.raises(OSError, match="cancelled"):
                await first
            await asyncio.wait_for(disconnected[0].wait(), 2)
            elapsed_ms = (perf_counter() - cancelled_at) * 1000
            print(f"Owned HTTP request disconnected in {elapsed_ms:.1f} ms")
            assert not disconnected[1].is_set() and not second.done()
            release[1].set()
            result = await second
            assert result.exit_code == 0 and json.loads(result.stdout)["assertions"] == 1
        finally:
            stop.set()
            for event in release:
                event.set()
            await asyncio.gather(first, *([second] if second else []), return_exceptions=True)
