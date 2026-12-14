"""Paired browser providers cannot replay or cross execution boundaries."""

import asyncio
import json
import threading
from unittest.mock import AsyncMock, Mock

import pytest

from zeekagent.domain.errors import ServiceError
from zeekagent.modules.capabilities.browser.api.browser_sdk_runtime import (
    SDK_VERSION,
    shared_assets_digest,
)
from zeekagent.modules.capabilities.browser.api.desktop_executor import DesktopBrowserExecutor
from zeekagent.modules.capabilities.browser.api.desktop_host import DesktopBrowserHost
from zeekagent.modules.capabilities.files.api.file_reads import ReadOnlyFiles


def paired(*, listening=True):
    host = DesktopBrowserHost("private")
    epoch = host.register(
        dict(
            protocol=1,
            sdk=SDK_VERSION,
            electron="45",
            chromium="156",
            assets=shared_assets_digest(),
            host="a" * 64,
        )
    )
    if listening:
        host.open_events(epoch)
    return host, epoch


def test_unpaired_provider_cannot_authenticate():
    with pytest.raises(PermissionError):
        DesktopBrowserHost().authenticate("private")


@pytest.mark.parametrize("replacement_online", [True, False])
def test_disconnected_browser_cannot_reclaim_a_replacement_registration(replacement_online):
    host, original = paired()
    host.disconnected(original)
    replacement = host.register(dict(host.capability))
    if not replacement_online:
        host.disconnected(replacement)
    with pytest.raises(PermissionError):
        host.reconnect(original)
    assert host.epoch == (replacement if replacement_online else "")
    assert host.reconnect(replacement) != replacement


def test_only_one_control_stream_can_consume_a_browser_registration(tmp_path):
    host, original = paired(listening=False)
    host.open_events(original)
    with pytest.raises(ValueError):
        host.open_events(original)
    first = host.submit(tmp_path, {}, {"run_id": "held"})
    replacement = host.reconnect(original)
    assert first.closed and replacement != original
    assert host.reconnect(original) == replacement
    events = host.open_events(replacement)
    host.disconnected(original)
    with pytest.raises(PermissionError):
        host.reconnect(original)
    second = host.submit(tmp_path, {}, {"run_id": "next"})
    assert events.get_nowait()["execution_id"] == second.id and host.epoch == replacement


@pytest.mark.parametrize("renew", [False, True])
def test_unobserved_browser_registration_cannot_accept_a_workspace_page(tmp_path, renew):
    host, epoch = paired(listening=False)
    if renew:
        host.open_events(epoch)
        host.disconnected(epoch)
        epoch = host.reconnect(epoch)
    with pytest.raises(OSError, match="unavailable"):
        host.submit(tmp_path, {}, {"run_id": "still-offline"})
    assert not host.jobs
    events = host.open_events(epoch)
    job = host.submit(tmp_path, {}, {"run_id": "online"})
    assert events.get_nowait()["execution_id"] == job.id and events.empty()


@pytest.mark.parametrize("retirement", ["close", "disconnect"])
async def test_a_finished_snapshot_read_rechecks_its_execution_before_releasing_bytes(
    tmp_path, monkeypatch, retirement
):
    host, epoch = paired()
    (tmp_path / "index.html").write_text("Owned snapshot.", encoding="utf-8")
    application = Mock(entry_digest=None)
    job = host.submit(tmp_path, {"entry_path": "index.html"}, {"run_id": "owned"}, application)
    host.claim(job.id, epoch)
    reading, release = threading.Event(), threading.Event()
    original = ReadOnlyFiles.bytes

    def read(self, path, control):
        contents = original(self, path, control)
        reading.set()
        if not release.wait(5):
            raise TimeoutError("The fixture did not release its read.")
        return contents

    monkeypatch.setattr(ReadOnlyFiles, "bytes", read)
    pending = asyncio.create_task(host.resource(job.id, epoch, "index.html"))
    try:
        assert await asyncio.to_thread(reading.wait, 3)
        if retirement == "close":
            host.close(job)
        else:
            host.disconnected(epoch)
    finally:
        release.set()
    with pytest.raises(PermissionError):
        await pending
    assert application.entry_digest is None


@pytest.mark.parametrize("revocation", ["stop", "disconnect"])
async def test_revoked_ready_report_cannot_start_the_workspace_application(tmp_path, revocation):
    host, epoch = paired()
    stopped = asyncio.Event()
    application = Mock(open=AsyncMock(), close=AsyncMock())
    scenario = {
        "engine": "chromium",
        "entry_mode": "http",
        "entry_path": "index.html",
        "input_paths": ["index.html", "service.py"],
        "service": {"entry_path": "service.py", "mount": "/api", "handoff_id": "delivery"},
    }
    journal = AsyncMock()
    running = asyncio.create_task(
        DesktopBrowserExecutor(tmp_path, host, lambda: {}, None, application).run(
            [json.dumps(scenario)],
            tmp_path,
            journal,
            timeout_seconds=3,
            max_output_bytes=100000,
            stop=stopped,
        )
    )
    identifier = (await host.events.get())["execution_id"]
    host.claim(identifier, epoch)
    ready = {
        "sequence": 1,
        "kind": "ready",
        "payload": {
            "security": dict(
                renderer_sandbox=True, node_integration_disabled=True, isolated_session=True
            )
        },
    }
    pending = asyncio.create_task(host.report(identifier, epoch, ready))
    loop = asyncio.get_running_loop()
    if revocation == "stop":
        loop.call_soon(stopped.set)
    else:
        loop.call_soon(host.disconnected, epoch)
    acknowledgement = await pending
    with pytest.raises(OSError, match="cancelled" if revocation == "stop" else "disconnected"):
        await running
    application.open.assert_not_awaited()
    application.close.assert_not_awaited()
    journal.assert_not_awaited()
    assert acknowledgement == {"continue": False}
    assert not host.jobs


async def test_disconnect_during_checkpoint_commit_keeps_the_record_and_withholds_next_action(
    tmp_path,
):
    host, epoch = paired()
    committing, release = asyncio.Event(), asyncio.Event()
    retained = []

    async def journal(stream, data):
        record = json.loads(data)
        if record["kind"] == "intent":
            committing.set()
            await release.wait()
        retained.append(record["kind"])

    running = asyncio.create_task(
        DesktopBrowserExecutor(tmp_path, host, lambda: {}, None).run(
            [
                json.dumps(
                    dict(
                        engine="chromium",
                        entry_path="index.html",
                        input_paths=["index.html"],
                        calls=[],
                    )
                )
            ],
            tmp_path,
            journal,
            timeout_seconds=3,
            max_output_bytes=100000,
        )
    )
    identifier = (await host.events.get())["execution_id"]
    host.claim(identifier, epoch)
    await host.report(
        identifier,
        epoch,
        {
            "sequence": 1,
            "kind": "ready",
            "payload": {
                "security": dict(
                    renderer_sandbox=True, node_integration_disabled=True, isolated_session=True
                )
            },
        },
    )
    pending = asyncio.create_task(
        host.report(
            identifier,
            epoch,
            {
                "sequence": 2,
                "kind": "intent",
                "payload": {"index": 0, "tool": "browser_navigate"},
            },
        )
    )
    await asyncio.wait_for(committing.wait(), 2)
    try:
        with pytest.raises(ValueError, match="active"):
            host.register(dict(host.capability))
        host.disconnected(epoch)
        replacement = host.register(dict(host.capability))
        host.open_events(replacement)
        sibling = host.submit(tmp_path, {}, {"operation_id": "new-workspace"})
        assert (await host.events.get())["execution_id"] == sibling.id
        assert host.claim(sibling.id, replacement)["owner"]["operation_id"] == "new-workspace"
        assert not running.done()
    finally:
        release.set()
        acknowledgement = await pending
        with pytest.raises(OSError, match="disconnected"):
            await running
    assert retained == ["ready", "intent"]
    assert acknowledgement == {"continue": False}
    assert host.events.empty() and host.get(sibling.id, replacement) is sibling
    host.close(sibling)
    assert not host.jobs


@pytest.mark.parametrize("ending", ["retry", "close", "disconnect"])
async def test_backpressured_browser_receipts_settle_once_after_transport_changes(tmp_path, ending):
    host, epoch = paired()
    job = host.submit(tmp_path, {}, {"operation_id": "inventory"})
    host.claim(job.id, epoch)
    frames = [{"sequence": i, "kind": "artifact", "payload": {"chunk": i}} for i in range(1, 4)]
    waiting = [asyncio.create_task(host.report(job.id, epoch, frame)) for frame in frames]
    await asyncio.sleep(0)
    try:
        if ending == "retry":
            waiting[-1].cancel()
            with pytest.raises(asyncio.CancelledError):
                await waiting[-1]
            with pytest.raises(ValueError, match="different data"):
                await host.report(job.id, epoch, {**frames[-1], "payload": {"chunk": "changed"}})
            waiting[-1] = asyncio.create_task(host.report(job.id, epoch, frames[-1]))
            accepted = []
            for _ in frames:
                frame, reply = await asyncio.wait_for(job.next_report(), 1)
                accepted.append(frame)
                reply.set_result({"continue": True})
            assert accepted == frames
        elif ending == "close":
            host.close(job)
        else:
            host.disconnected(epoch)
        responses = await asyncio.wait_for(asyncio.gather(*waiting), 1)
        assert responses == [{"continue": ending == "retry"}] * len(frames)
    finally:
        host.close(job)
        for waiter in waiting:
            waiter.cancel()
        await asyncio.gather(*waiting, return_exceptions=True)


async def test_committed_browser_receipt_replays_while_new_reports_wait_for_capacity(tmp_path):
    host, epoch = paired()
    job = host.submit(tmp_path, {}, {"operation_id": "ledger"})
    host.claim(job.id, epoch)
    frames = [{"sequence": i, "kind": "artifact", "payload": {"chunk": i}} for i in range(1, 5)]
    first = asyncio.create_task(host.report(job.id, epoch, frames[0]))
    _, confirmation = await job.next_report()
    confirmation.set_result({"continue": True, "artifact": {"artifact_id": "retained"}})
    original = await first
    pending = [asyncio.create_task(host.report(job.id, epoch, frame)) for frame in frames[1:]]
    await asyncio.sleep(0)
    try:
        assert await asyncio.wait_for(host.report(job.id, epoch, frames[0]), 1) == original
        assert not any(request.done() for request in pending)
    finally:
        host.close(job)
        await asyncio.gather(*pending)


@pytest.mark.parametrize("delivered", [False, True], ids=["request-lost", "reply-lost"])
async def test_lost_claim_ends_before_browser_admission_without_replay(tmp_path, delivered):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from zeekagent.modules.service.internal.api.browser_hosts import router

    host, epoch = paired()
    app = FastAPI()
    app.state.browser_host = host
    app.include_router(router)
    sink = AsyncMock()
    running = asyncio.create_task(
        DesktopBrowserExecutor(tmp_path, host, lambda: {}, None).run(
            [json.dumps({"entry_path": "index.html", "input_paths": ["index.html"]})],
            tmp_path,
            sink,
            timeout_seconds=3,
            max_output_bytes=100000,
        )
    )
    identifier = (await host.events.get())["execution_id"]
    attempt = "b" * 32
    try:
        headers = {
            "x-zeek-browser-key": "private",
            "x-zeek-browser-epoch": epoch,
            "x-zeek-browser-claim": attempt,
        }
        async with AsyncClient(
            transport=ASGITransport(app), base_url="http://127.0.0.1/api/v1/", headers=headers
        ) as client:
            if delivered:
                claim = await client.post(
                    f"browser-hosts/{epoch}/claims", json={"execution_id": identifier}
                )
                assert claim.status_code == 200
            stopped = await client.post(f"browser-executions/{identifier}/claim-failure", json={})
            assert stopped.status_code == 200 and stopped.json() == {"continue": True}
        result = await running
        assert result.exit_code == 1
        assert json.loads(result.stdout)["failure_phase"] == "preparation"
        assert [
            json.loads(call.args[1])["kind"]
            for call in sink.await_args_list
            if call.args[0] == "stderr"
        ] == ["fatal"]
        with pytest.raises(PermissionError):
            host.claim(identifier, epoch, attempt)
    finally:
        running.cancel()
        await asyncio.gather(running, return_exceptions=True)


async def test_claim_failure_cannot_replace_another_attempt_or_an_admitted_report(tmp_path):
    host, epoch = paired()
    job = host.submit(tmp_path, {}, {})
    attempt = "b" * 32
    host.claim(job.id, epoch, attempt)
    with pytest.raises(PermissionError):
        await host.claim_failure(job.id, epoch, "c" * 32)
    with pytest.raises(PermissionError):
        await host.claim_failure(job.id, "stale", attempt)
    ready = {"sequence": 1, "kind": "ready", "payload": {}}
    sending = asyncio.create_task(host.report(job.id, epoch, ready))
    try:
        _, reply = await job.next_report()
        with pytest.raises(PermissionError):
            await host.claim_failure(job.id, epoch, attempt)
        reply.set_result({"continue": True})
        assert await sending == {"continue": True}
    finally:
        host.close(job)
        await asyncio.gather(sending, return_exceptions=True)


async def test_early_failure_acknowledges_once_without_starting_the_adopted_service(tmp_path):
    host, epoch = paired()
    application = Mock(open=AsyncMock(), close=AsyncMock())
    scenario = {
        "engine": "chromium",
        "entry_mode": "http",
        "entry_path": "index.html",
        "input_paths": ["index.html", "service.py"],
        "service": {"entry_path": "service.py", "mount": "/api", "handoff_id": "delivery"},
    }
    sink = AsyncMock()
    running = asyncio.create_task(
        DesktopBrowserExecutor(tmp_path, host, lambda: {}, None, application).run(
            [json.dumps(scenario)],
            tmp_path,
            sink,
            timeout_seconds=3,
            max_output_bytes=100000,
        )
    )
    identifier = (await host.events.get())["execution_id"]
    host.claim(identifier, epoch)
    failure = {
        "sequence": 1,
        "kind": "fatal",
        "payload": {"phase": "preparation", "error": "Preparing the page failed."},
    }
    ack = await host.report(identifier, epoch, failure)
    result = await running
    application.open.assert_not_awaited()
    assert result.exit_code == 1 and json.loads(result.stdout)["failure_phase"] == "preparation"
    assert ack == {"continue": True} and await host.report(identifier, epoch, failure) == ack
    events = [json.loads(call.args[1]) for call in sink.await_args_list if call.args[0] == "stderr"]
    assert events == [
        {"browser_checkpoint": 1, "kind": "fatal", "index": None, "phase": "preparation"}
    ]
    with pytest.raises(PermissionError):
        await host.report(identifier, epoch, {**failure, "payload": {"error": "Different report"}})


@pytest.mark.parametrize("prior", ["untagged", "ready", "intent"])
async def test_unconfirmed_or_post_action_failure_keeps_the_recovery_boundary(tmp_path, prior):
    host, epoch = paired()
    running = asyncio.create_task(
        DesktopBrowserExecutor(tmp_path, host, lambda: {}, None).run(
            [json.dumps({"entry_path": "index.html", "input_paths": ["index.html"]})],
            tmp_path,
            AsyncMock(),
            timeout_seconds=3,
            max_output_bytes=100000,
        )
    )
    identifier = (await host.events.get())["execution_id"]
    host.claim(identifier, epoch)
    previous = []
    if prior != "untagged":
        previous.append(
            (
                "ready",
                {
                    "security": {
                        "renderer_sandbox": True,
                        "node_integration_disabled": True,
                        "isolated_session": True,
                    }
                },
            )
        )
    if prior == "intent":
        previous.append(("intent", {"index": 0, "tool": "browser_navigate"}))
    for sequence, (kind, payload) in enumerate(previous, 1):
        await host.report(
            identifier, epoch, {"sequence": sequence, "kind": kind, "payload": payload}
        )
    payload = {"error": "Page lost"}
    if previous:
        payload["phase"] = "preparation"
    report = {"sequence": len(previous) + 1, "kind": "fatal", "payload": payload}
    assert await host.report(identifier, epoch, report) == {"continue": False}
    with pytest.raises(OSError, match="Page lost"):
        await running
    with pytest.raises(PermissionError):
        await host.report(identifier, epoch, report)


def test_wrong_pairing_secret_is_rejected():
    with pytest.raises(PermissionError):
        DesktopBrowserHost("private").authenticate("different")


async def test_browser_evidence_keeps_its_original_host_across_pairing_during_cleanup(tmp_path):
    host, epoch = paired()
    original = dict(host.capability)
    closing, release = asyncio.Event(), asyncio.Event()

    async def close_source():
        closing.set()
        await release.wait()

    application = Mock(
        open=AsyncMock(),
        close=close_source,
        observe_step=Mock(return_value=None),
        in_flight=0,
        receipt=lambda: {},
        exchanges=[],
    )
    scenario = {
        "entry_mode": "http",
        "entry_path": "index.html",
        "input_paths": ["index.html", "service.py"],
        "service": {"entry_path": "service.py", "mount": "/api", "handoff_id": "delivery"},
    }
    running = asyncio.create_task(
        DesktopBrowserExecutor(tmp_path, host, lambda: {}, None, application).run(
            [json.dumps(scenario)],
            tmp_path,
            AsyncMock(),
            timeout_seconds=3,
            max_output_bytes=100000,
        )
    )
    identifier = (await host.events.get())["execution_id"]
    host.claim(identifier, epoch)
    security = dict(renderer_sandbox=True, node_integration_disabled=True, isolated_session=True)
    reports = [
        ("ready", {"security": security}),
        ("intent", {"index": 0, "tool": "browser_navigate"}),
        (
            "step",
            {"index": 0, "step": {"tool": "browser_navigate", "status": "success", "files": []}},
        ),
        ("done", {}),
    ]
    try:
        for sequence, (kind, payload) in enumerate(reports, 1):
            await host.report(
                identifier, epoch, dict(sequence=sequence, kind=kind, payload=payload)
            )
        await asyncio.wait_for(closing.wait(), 2)
        replacement = host.register({**original, "chromium": "replacement", "host": "b" * 64})
        assert replacement != epoch
    finally:
        release.set()
    result = await running
    report = json.loads(result.stdout)
    assert result.exit_code == 0 and report["completed_calls"] == 1
    assert report["host"] == original and report["version"] == original["chromium"]


def test_claim_cannot_replay_an_execution(tmp_path):
    host, epoch = paired()
    job = host.submit(tmp_path, {}, {"operation_id": "owned"})
    assert host.claim(job.id, epoch)["owner"]["operation_id"] == "owned"
    with pytest.raises(ValueError, match="already claimed"):
        host.claim(job.id, epoch)
    with pytest.raises(PermissionError):
        host.claim(job.id, "other")


@pytest.mark.asyncio
async def test_duplicate_report_returns_saved_acknowledgement_without_executing_again(tmp_path):
    host, epoch = paired()
    job = host.submit(tmp_path, {}, {})
    host.claim(job.id, epoch)
    report = {"sequence": 1, "kind": "intent", "payload": {"index": 0}}
    first = asyncio.create_task(host.report(job.id, epoch, report))
    received, reply = await asyncio.wait_for(job.next_report(), 2)
    assert received == report
    reply.set_result({"continue": True})
    assert await first == await host.report(job.id, epoch, report) == {"continue": True}
    assert job.reports.empty()
    with pytest.raises(ValueError, match="different data"):
        await host.report(job.id, epoch, {**report, "kind": "done"})
    terminal = {"sequence": 2, "kind": "done", "payload": {}}
    finishing = asyncio.create_task(host.report(job.id, epoch, terminal))
    _, saved = await job.next_report()
    saved.set_result({"continue": True})
    await finishing
    host.close(job)
    assert await host.report(job.id, epoch, terminal) == {"continue": True}
    with pytest.raises(PermissionError):
        await host.report(job.id, epoch, report)
    assert job.reports.empty()


@pytest.mark.asyncio
async def test_snapshot_resource_cannot_escape_its_execution(tmp_path):
    host, epoch = paired()
    (tmp_path / "index.html").write_text("owned")
    job = host.submit(tmp_path, {}, {})
    host.claim(job.id, epoch)
    assert await host.resource(job.id, epoch, "index.html") == b"owned"
    with pytest.raises((ValueError, PermissionError, ServiceError)):
        await host.resource(job.id, epoch, "../outside")
    host.close(job)
    with pytest.raises(PermissionError):
        await host.resource(job.id, epoch, "index.html")


@pytest.mark.asyncio
async def test_executor_persists_intent_before_grant_and_counts_only_declared_assertions(tmp_path):
    import json

    from zeekagent.modules.capabilities.browser.api.desktop_executor import DesktopBrowserExecutor

    host, epoch = paired()
    journal = []

    async def sink(stream, data):
        journal.append((stream, data))

    scenario = {
        "engine": "chromium",
        "entry_path": "index.html",
        "input_paths": ["index.html"],
        "calls": [{"tool": "browser_verify_text_visible", "arguments": {"text": "Ready"}}],
    }
    executor = DesktopBrowserExecutor(tmp_path, host, lambda: {"operation_id": "owned"}, None)
    running = asyncio.create_task(
        executor.run(
            [json.dumps(scenario)], tmp_path, sink, timeout_seconds=10, max_output_bytes=100000
        )
    )
    event = await asyncio.wait_for(host.events.get(), 2)
    identifier = event["execution_id"]
    host.claim(identifier, epoch)
    await host.report(
        identifier,
        epoch,
        {
            "sequence": 1,
            "kind": "ready",
            "payload": {
                "security": {
                    "renderer_sandbox": True,
                    "node_integration_disabled": True,
                    "isolated_session": True,
                }
            },
        },
    )
    sequence = 1
    for index, tool in enumerate(("browser_navigate", "browser_verify_text_visible")):
        sequence += 1
        ack = await host.report(
            identifier,
            epoch,
            {"sequence": sequence, "kind": "intent", "payload": {"index": index, "tool": tool}},
        )
        assert ack["continue"]
        assert json.loads(journal[-1][1])["kind"] == "intent"
        sequence += 1
        await host.report(
            identifier,
            epoch,
            {
                "sequence": sequence,
                "kind": "step",
                "payload": {
                    "index": index,
                    "step": {"tool": tool, "status": "success", "files": []},
                },
            },
        )
    await host.report(identifier, epoch, {"sequence": sequence + 1, "kind": "done", "payload": {}})
    result = await running
    assert result.exit_code == 0
    assert json.loads(result.stdout)["assertions"] == 1
    assert json.loads(result.stdout)["security"]["outer_appcontainer"] is False
    checkpoints = [json.loads(data) for stream, data in journal if stream == "stderr"]
    assert [item["step"]["tool"] for item in checkpoints if item["kind"] == "step"] == [
        "browser_navigate",
        "browser_verify_text_visible",
    ]


@pytest.mark.asyncio
async def test_disconnect_after_intent_preserves_journal_without_replaying_the_action(tmp_path):
    import json

    from zeekagent.modules.capabilities.browser.api.desktop_executor import DesktopBrowserExecutor

    host, epoch = paired()
    journal = []

    async def sink(stream, data):
        journal.append((stream, json.loads(data)))

    scenario = {
        "engine": "chromium",
        "entry_path": "index.html",
        "input_paths": ["index.html"],
        "calls": [],
    }
    running = asyncio.create_task(
        DesktopBrowserExecutor(tmp_path, host, lambda: {}, None).run(
            [json.dumps(scenario)], tmp_path, sink, timeout_seconds=5, max_output_bytes=100000
        )
    )
    event = await host.events.get()
    identifier = event["execution_id"]
    host.claim(identifier, epoch)
    await host.report(
        identifier,
        epoch,
        {
            "sequence": 1,
            "kind": "ready",
            "payload": {
                "security": {
                    "renderer_sandbox": True,
                    "node_integration_disabled": True,
                    "isolated_session": True,
                }
            },
        },
    )
    await host.report(
        identifier,
        epoch,
        {"sequence": 2, "kind": "intent", "payload": {"index": 0, "tool": "browser_navigate"}},
    )
    host.disconnected(epoch)
    with pytest.raises(OSError, match="reconciliation"):
        await running
    assert [entry[1]["kind"] for entry in journal] == ["ready", "intent"]
    assert not host.jobs
    with pytest.raises(PermissionError):
        host.claim(identifier, epoch)


@pytest.mark.asyncio
async def test_insecure_renderer_is_rejected_before_an_action_is_granted(tmp_path):
    import json

    from zeekagent.modules.capabilities.browser.api.desktop_executor import DesktopBrowserExecutor

    host, epoch = paired()
    journal = []

    async def sink(stream, data):
        journal.append((stream, data))

    running = asyncio.create_task(
        DesktopBrowserExecutor(tmp_path, host, lambda: {}, None).run(
            [
                json.dumps(
                    {
                        "engine": "chromium",
                        "entry_path": "index.html",
                        "input_paths": ["index.html"],
                        "calls": [],
                    }
                )
            ],
            tmp_path,
            sink,
            timeout_seconds=5,
            max_output_bytes=100000,
        )
    )
    identifier = (await host.events.get())["execution_id"]
    host.claim(identifier, epoch)
    ack = await host.report(
        identifier,
        epoch,
        {
            "sequence": 1,
            "kind": "ready",
            "payload": {
                "security": {
                    "renderer_sandbox": False,
                    "node_integration_disabled": True,
                    "isolated_session": True,
                }
            },
        },
    )
    assert ack == {"continue": False}
    with pytest.raises(ValueError, match="security profile"):
        await running
    assert journal == []


@pytest.mark.asyncio
async def test_failed_start_journal_revokes_the_unstarted_browser_lease(tmp_path):
    import json

    from zeekagent.modules.capabilities.browser.api.desktop_executor import DesktopBrowserExecutor

    host, _ = paired()

    async def started(_pid):
        raise OSError("Start journal unavailable")

    async def sink(_stream, _data):
        raise AssertionError("No browser step was admitted.")

    with pytest.raises(OSError, match="Start journal"):
        await DesktopBrowserExecutor(tmp_path, host, lambda: {}, None).run(
            [json.dumps({"entry_path": "index.html", "input_paths": ["index.html"]})],
            tmp_path,
            sink,
            timeout_seconds=3,
            max_output_bytes=1000,
            started=started,
        )
    assert host.jobs == {}


@pytest.mark.asyncio
async def test_host_http_rejects_web_origin_and_missing_pairing_secret():
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from zeekagent.modules.service.internal.api.browser_hosts import router

    app = FastAPI()
    app.state.browser_host = DesktopBrowserHost("private")
    app.include_router(router)

    @app.exception_handler(ServiceError)
    async def failure(_request, error):
        from fastapi.responses import JSONResponse

        return JSONResponse({"error": str(error)}, status_code=error.status_code)

    async with AsyncClient(transport=ASGITransport(app), base_url="http://127.0.0.1") as client:
        for headers in (
            {},
            {"x-zeek-browser-key": "different"},
            {"x-zeek-browser-key": "private", "origin": "https://preview.zeek.invalid"},
        ):
            result = await client.post("/api/v1/browser-hosts/register", json={}, headers=headers)
            assert result.status_code == 403
