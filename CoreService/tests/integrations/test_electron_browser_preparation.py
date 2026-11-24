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
        port = listener.getsockname()[1]
        async with (
            app.router.lifespan_context(app),
            browser_server(app, listener),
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


def cut_control_stream(server, epoch):
    (stream,) = [
        connection
        for connection in server.server_state.connections
        if (connection.scope or {}).get("path") == f"/api/v1/browser-hosts/{epoch}/events"
    ]
    stream.transport.abort()


async def test_live_electron_repairs_only_its_broken_control_stream(tmp_path):
    from fastapi.responses import JSONResponse

    site = tmp_path / "stock"
    site.mkdir()
    (site / "index.html").write_text("<output>Stock verified</output>", encoding="utf-8")
    secret = secrets.token_hex(32)
    writing, committed = asyncio.Event(), asyncio.Event()
    journals = {"initial": [], "next": []}
    renewals = []
    reconnected = asyncio.Event()

    async def verify(host, name):
        async def journal(stream, data):
            if stream == "stderr":
                kind = json.loads(data)["kind"]
                if name == "initial" and kind == "intent":
                    writing.set()
                    await committed.wait()
                journals[name].append(kind)

        scenario = dict(
            entry_path="index.html",
            input_paths=["index.html"],
            calls=[
                {"tool": "browser_verify_text_visible", "arguments": {"text": "Stock verified"}}
            ],
        )
        owner = dict(session_id=name, run_id=name, operation_id=name, generation=1)
        return await DesktopBrowserExecutor(site, host, lambda: owner, None).run(
            [json.dumps(scenario)], site, journal, timeout_seconds=12, max_output_bytes=100000
        )

    with loopback_listener() as listener:
        port = listener.getsockname()[1]
        app = create_app(
            AppSettings(data_dir=tmp_path / "service", port=port),
            browser_host_secret=secret,
            start_executor=False,
        )

        @app.middleware("http")
        async def lose_first_renewal_reply(request, call_next):
            response = await call_next(request)
            if request.url.path == "/api/v1/browser-hosts/reconnect":
                renewals.append(
                    (request.headers.get("x-zeek-browser-epoch"), app.state.browser_host.epoch)
                )
                if len(renewals) == 1:
                    return JSONResponse({}, status_code=503)
            if (
                len(renewals) >= 2
                and request.url.path
                == f"/api/v1/browser-hosts/{app.state.browser_host.epoch}/events"
                and response.status_code == 200
            ):
                reconnected.set()
            return response

        async with (
            app.router.lifespan_context(app),
            browser_server(app, listener) as server,
            browser_process(app, tmp_path / "desktop", secret, port, background=True) as desktop,
        ):
            host = app.state.browser_host
            original = host.epoch
            first = asyncio.create_task(verify(host, "initial"))
            try:
                await asyncio.wait_for(writing.wait(), 4)
                interrupted_at = perf_counter()
                cut_control_stream(server, original)
                await asyncio.wait_for(reconnected.wait(), 4)
                elapsed_ms = (perf_counter() - interrupted_at) * 1000
                assert renewals == [(original, host.epoch)] * 2 and desktop.returncode is None
                result = await verify(host, "next")
                assert not first.done() and result.exit_code == 0
                assert json.loads(result.stdout)["assertions"] == 1
                assert journals["next"].count("step") == 2 and journals["next"][-1] == "done"
            finally:
                committed.set()
                outcome = (await asyncio.gather(first, return_exceptions=True))[0]
            assert isinstance(outcome, OSError) and "disconnected" in str(outcome)
            assert journals["initial"] == ["ready", "intent"] and not host.jobs
            (tmp_path / "recovery.json").write_text(
                json.dumps(
                    {
                        "desktop_pid": desktop.pid,
                        "recovery_ms": round(elapsed_ms, 1),
                        "renewal_requests": len(renewals),
                        "previous_checkpoints": journals["initial"],
                        "new_assertions": json.loads(result.stdout)["assertions"],
                    }
                ),
                encoding="utf-8",
            )


@pytest.mark.parametrize("ending", ["shutdown", "replacement"])
async def test_a_retiring_desktop_stops_renewing_its_browser_registration(tmp_path, ending):
    from fastapi.responses import JSONResponse

    renewing, release, finished, repeated = (asyncio.Event() for _ in range(4))
    statuses = []
    secret = secrets.token_hex(32)
    with loopback_listener() as listener:
        port = listener.getsockname()[1]
        app = create_app(
            AppSettings(data_dir=tmp_path / "service", port=port),
            browser_host_secret=secret,
            start_executor=False,
        )

        @app.middleware("http")
        async def hold_renewal(request, call_next):
            if request.url.path != "/api/v1/browser-hosts/reconnect":
                return await call_next(request)
            if renewing.is_set():
                repeated.set()
            renewing.set()
            await release.wait()
            response = (
                JSONResponse({}, status_code=503)
                if ending == "shutdown"
                else await call_next(request)
            )
            statuses.append(response.status_code)
            finished.set()
            return response

        root = tmp_path / "original"
        async with (
            app.router.lifespan_context(app),
            browser_server(app, listener) as server,
            browser_process(app, root, secret, port, background=True) as original,
        ):
            host = app.state.browser_host
            cut_control_stream(server, host.epoch)
            try:
                await asyncio.wait_for(renewing.wait(), 3)
                if ending == "shutdown":
                    (root / "result.json").write_text("[]")
                    await asyncio.wait_for(original.wait(), 3)
                    assert original.returncode == 0 and not host.listening
                    release.set()
                    await asyncio.wait_for(finished.wait(), 2)
                else:
                    async with browser_process(
                        app,
                        tmp_path / "replacement",
                        secret,
                        port,
                        background=True,
                        compiled_host=root / "browser.cjs",
                    ):
                        replacement = host.epoch
                        release.set()
                        await asyncio.wait_for(finished.wait(), 2)
                        with pytest.raises(TimeoutError):
                            await asyncio.wait_for(repeated.wait(), 1)
                        assert (
                            original.returncode is None
                            and host.epoch == replacement
                            and host.listening
                        )
                assert statuses == [503 if ending == "shutdown" else 403]
            finally:
                release.set()


@asynccontextmanager
async def browser_workspace(
    tmp_path,
    *,
    held_claim=None,
    configure=None,
    checkpoint=None,
    isolated_pages=False,
    resource_group=None,
    observe_resources=True,
    device_scale=None,
):
    site = tmp_path / "snapshot"
    site.mkdir()
    (site / "index.html").write_text("<h1>Packing verified</h1>", encoding="utf-8")
    root = tmp_path / "paired"
    secret = secrets.token_hex(32)
    journal = []

    async def sink(stream, data):
        if stream == "stderr":
            journal.append(json.loads(data))
            if checkpoint:
                await checkpoint(journal[-1])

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
            paired_browser(
                app,
                root,
                secret,
                listener,
                background=True,
                observe_resources=observe_resources,
                isolated_pages=isolated_pages,
                resource_group=resource_group,
                device_scale=device_scale,
            ),
        ):
            host = app.state.browser_host

            async def verify(workspace, stop=None, *, calls=None, publish=None):
                owner = dict(operation_id=workspace, session_id=workspace, run_id=workspace)
                scenario = {
                    "engine": "chromium",
                    "entry_path": "index.html",
                    "input_paths": ["index.html"],
                    "calls": calls
                    if calls is not None
                    else [
                        {
                            "tool": "browser_verify_text_visible",
                            "arguments": {"text": "Packing verified"},
                        }
                    ],
                }
                return await DesktopBrowserExecutor(site, host, lambda: owner, publish).run(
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


@pytest.mark.parametrize("fault", ["close", "crash"])
async def test_lost_visible_input_shield_retires_only_its_automatic_verification(tmp_path, fault):
    admitted, release = asyncio.Event(), asyncio.Event()

    async def hold_intent(entry):
        if entry["kind"] == "intent" and not admitted.is_set():
            admitted.set()
            await release.wait()

    async with browser_workspace(tmp_path, checkpoint=hold_intent) as (host, verify, root, journal):
        first = asyncio.create_task(verify("catalog"))
        try:
            await asyncio.wait_for(admitted.wait(), 5)
            (root / "interrupt-displayed-shield").write_text(
                json.dumps({"session": "catalog", "kind": fault})
            )
            async with asyncio.timeout(4):
                # The loss is acknowledged by a separate Electron process.
                while not (root / "displayed-shield-lost").exists():  # noqa: ASYNC110
                    await asyncio.sleep(0.02)
            release.set()
            with pytest.raises(OSError, match="input shield"):
                await first
            assert [entry["kind"] for entry in journal] == ["ready", "intent"]
            assert host.listening and not host.jobs
            result = await verify("packing")
            settled = json.loads(result.stdout)
            assert result.exit_code == 0 and settled["assertions"] == 1
            assert settled["security"]["isolated_session"]
        finally:
            release.set()
            await asyncio.gather(first, return_exceptions=True)


@pytest.mark.parametrize("obstacle", ["scratch", "closed-page", "controller-startup"])
async def test_failed_preparation_reaches_its_caller_and_next_workspace_can_verify(
    tmp_path, obstacle
):
    async with browser_workspace(tmp_path) as (host, verify, root, journal):
        original_epoch = host.epoch
        scratch = root / "scratch"
        if obstacle == "scratch":
            scratch.write_text("An existing file occupies this directory.", encoding="utf-8")
        elif obstacle == "closed-page":
            (root / "interrupt-first-load").touch()
        else:
            (root / "interrupt-controller-startup").touch()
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


@pytest.mark.parametrize(
    ("kind", "delay_at"),
    [
        ("intent", "before_admission"),
        ("intent", "lost_acknowledgement"),
        ("ready", "lost_acknowledgement"),
    ],
)
async def test_lost_page_settles_its_original_checkpoint_before_reporting_failure(
    tmp_path, kind, delay_at
):
    from fastapi.responses import JSONResponse

    paused, release = asyncio.Event(), asyncio.Event()
    received = []

    def hold_original(app):
        source = None

        @app.middleware("http")
        async def delay_checkpoint(request, call_next):
            nonlocal source
            path = request.url.path
            if not path.endswith("/reports"):
                return await call_next(request)
            report = await request.json()
            if source is None and report["kind"] == kind:
                source = path
            if path != source:
                return await call_next(request)
            first_attempt = not paused.is_set() and report["kind"] == kind
            if first_attempt and delay_at == "before_admission":
                paused.set()
                await release.wait()
            received.append(report)
            response = await call_next(request)
            if first_attempt and delay_at == "lost_acknowledgement":
                paused.set()
                await release.wait()
                return JSONResponse({}, status_code=503)
            return response

    async with browser_workspace(tmp_path, configure=hold_original) as (
        host,
        verify,
        root,
        journal,
    ):
        first = asyncio.create_task(verify("catalog"))
        try:
            await asyncio.wait_for(paused.wait(), 5)
            (root / "interrupt-displayed-shield").write_text(
                json.dumps({"session": "catalog", "kind": "close"})
            )
            async with asyncio.timeout(4):
                while not (root / "displayed-shield-lost").exists():  # noqa: ASYNC110
                    await asyncio.sleep(0.02)
            other = await verify("packing")
            assert other.exit_code == 0 and json.loads(other.stdout)["assertions"] == 1
            assert all(report["kind"] != "fatal" for report in received)
            release.set()
            with pytest.raises(OSError, match="input shield.*reconcile"):
                await first
            attempts = 2 if delay_at == "lost_acknowledgement" else 1
            sequence = 1 if kind == "ready" else 2
            expected = (
                {"index": 0, "tool": "browser_navigate"}
                if kind == "intent"
                else {
                    "security": {
                        "renderer_sandbox": True,
                        "node_integration_disabled": True,
                        "isolated_session": True,
                    }
                }
            )
            assert (
                received[:-1] == [dict(sequence=sequence, kind=kind, payload=expected)] * attempts
            )
            assert (received[-1]["sequence"], received[-1]["kind"]) == (sequence + 1, "fatal")
            assert "phase" not in received[-1]["payload"]
            assert [entry["kind"] for entry in journal].count("done") == 1
            assert [entry["kind"] for entry in journal].count("step") == 2
            assert host.listening and not host.jobs
        finally:
            release.set()
            await asyncio.gather(first, return_exceptions=True)


async def test_lost_preview_releases_its_snapshot_request_before_failure_is_acknowledged(tmp_path):
    reading, disconnected, reporting = (asyncio.Event() for _ in range(3))
    release_read, release_report = asyncio.Event(), asyncio.Event()

    def barriers(app):
        source = None

        @app.middleware("http")
        async def hold_original(request, call_next):
            nonlocal source
            path = request.url.path
            if (
                source is None
                and path.endswith("/resources")
                and request.query_params.get("path") == "index.html"
            ):
                source = path.rsplit("/", 1)[0]
                reading.set()
                while not release_read.is_set():
                    if await request.is_disconnected():
                        disconnected.set()
                        break
                    await asyncio.sleep(0.01)
            elif (
                source and path == source + "/reports" and (await request.json())["kind"] == "fatal"
            ):
                reporting.set()
                await release_report.wait()
            return await call_next(request)

    async with browser_workspace(tmp_path, configure=barriers) as (host, verify, root, journal):
        lost = asyncio.create_task(verify("catalog"))
        try:
            await asyncio.wait_for(reading.wait(), 5)
            started = perf_counter()
            (root / "interrupt-displayed-shield").write_text(
                json.dumps({"session": "catalog", "kind": "close"})
            )
            await asyncio.wait_for(reporting.wait(), 3)
            await asyncio.wait_for(disconnected.wait(), 2)
            elapsed_ms = (perf_counter() - started) * 1000
            print(f"Native loss and snapshot disconnect observed in {elapsed_ms:.1f} ms")
            other = await verify("packing")
            assert other.exit_code == 0 and json.loads(other.stdout)["assertions"] == 1
            assert not lost.done()
            release_report.set()
            with pytest.raises(OSError, match="input shield"):
                await lost
            assert host.listening and not host.jobs
            assert [entry["kind"] for entry in journal].count("done") == 1
        finally:
            release_report.set()
            release_read.set()
            await asyncio.gather(lost, return_exceptions=True)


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
