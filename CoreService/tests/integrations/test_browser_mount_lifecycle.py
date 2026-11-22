"""A workspace permission that was valid at dispatch cannot revive a retired browser execution."""

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest

from tests.integrations.test_desktop_browser_host import paired
from zeekagent.modules.capabilities.browser.api.desktop_executor import DesktopBrowserExecutor
from zeekagent.modules.capabilities.browser.api.snapshot_application import MountedApplication


@pytest.mark.parametrize("ending", ["stop", "disconnect"])
@pytest.mark.parametrize("boundary", ["open", "starting", "send", "settle"])
async def test_retiring_a_browser_during_preparation_or_io_revokes_its_mount(
    tmp_path, ending, boundary
):
    host, epoch = paired()
    stop = asyncio.Event()
    checking, permitted = asyncio.Event(), asyncio.Event()
    writing, committed = asyncio.Event(), asyncio.Event()
    hold_permission = boundary == "open"
    reason = "cancelled" if ending == "stop" else "disconnected"
    delivered = []
    recorded = []

    async def permit():
        if hold_permission:
            checking.set()
            await permitted.wait()

    async def read(method, path, media, body, *, port, before_send):
        nonlocal hold_permission
        await before_send()
        delivered.append((method, path))
        hold_permission = boundary == "settle"
        return SimpleNamespace(
            status=200, sequence=1, body=b"stock", content_type="text/plain", location=None
        )

    async def journal(stream, data):
        if stream != "stderr":
            return
        kind = json.loads(data)["kind"]
        recorded.append(kind)
        if kind == "intent":
            writing.set()
            await committed.wait()

    async def start():
        if boundary == "starting":
            checking.set()
            await permitted.wait()

    workspace = MagicMock()
    workspace.__aenter__.side_effect = start
    workspace.request = AsyncMock(side_effect=read)
    mount = MountedApplication(workspace, {}, permit)
    scenario = dict(
        entry_mode="http",
        entry_path="index.html",
        input_paths=["index.html", "stock.py"],
        service=dict(entry_path="stock.py", mount="/api", handoff_id="stock-service"),
    )
    executor = DesktopBrowserExecutor(tmp_path, host, lambda: {"run_id": "stock"}, None, mount)
    run = asyncio.create_task(
        executor.run(
            [json.dumps(scenario)],
            tmp_path,
            journal,
            timeout_seconds=5,
            max_output_bytes=100000,
            stop=stop,
        )
    )
    identifier = (await host.events.get())["execution_id"]
    host.claim(identifier, epoch)
    ready = dict(renderer_sandbox=True, node_integration_disabled=True, isolated_session=True)

    def report(sequence, kind, payload):
        return asyncio.create_task(
            host.report(identifier, epoch, dict(sequence=sequence, kind=kind, payload=payload))
        )

    reported = [report(1, "ready", {"security": ready})]
    exchange = None
    try:
        if boundary in {"send", "settle"}:
            assert await reported[0] == {"continue": True}
            reported.append(report(2, "intent", {"tool": "browser_navigate", "index": 0}))
            await asyncio.wait_for(writing.wait(), 2)
            hold_permission = boundary == "send"
            exchange = asyncio.create_task(
                mount.exchange(str(uuid4()), "GET", "/api/stock", "", b"", 80)
            )
        await asyncio.wait_for(checking.wait(), 2)
        if ending == "stop":
            stop.set()
        else:
            host.disconnected(epoch)
        permitted.set()
        if exchange is not None:
            with pytest.raises(OSError, match=reason):
                await asyncio.wait_for(exchange, 2)
    finally:
        permitted.set()
        committed.set()
        outcome, *acks = await asyncio.gather(run, *reported, return_exceptions=True)
        if exchange is not None:
            await asyncio.gather(exchange, return_exceptions=True)
    assert isinstance(outcome, OSError) and reason in str(outcome)
    assert acks[-1] == {"continue": False}
    if boundary == "open":
        workspace.__aenter__.assert_not_awaited()
    if boundary == "starting":
        workspace.__aexit__.assert_awaited_once()
    assert recorded == (["ready", "intent"] if exchange else [])
    assert delivered == ([("GET", "/api/stock")] if boundary == "settle" else [])
    assert mount.exchanges == []
