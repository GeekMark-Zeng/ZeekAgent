"""Offline benchmark guards without starting a service, browser or workload."""

import asyncio
import json
import os
from contextlib import nullcontext
from io import StringIO
from types import SimpleNamespace

import httpx
import pytest

from tests.api.hyperagent_paired_browser import browser_process
from tests.benchmarks import native_service, test_hyperagent_saturation
from tests.benchmarks.test_native_endurance import ROOT, verify_restart


def legacy_host(tmp_path, wait, terminate):
    host = SimpleNamespace(listening=True, epoch=1)
    app = SimpleNamespace(state=SimpleNamespace(browser_host=host))

    def launch(*args, **kwargs):
        host.epoch += 1
        return SimpleNamespace(returncode=None, wait=wait, terminate=terminate)

    return browser_process(
        app,
        tmp_path / "host",
        "synthetic",
        1,
        compiled_host=tmp_path / "unused.cjs",
        resource_group=SimpleNamespace(launch=launch),
    )


@pytest.mark.parametrize("status", [0, 7])
async def test_legacy_cleanup_record_cannot_hide_a_failed_host_exit(tmp_path, status):
    async def wait():
        return status

    expected = pytest.raises(RuntimeError, match="code 7") if status else nullcontext()
    with expected:
        async with legacy_host(tmp_path, wait, lambda: pytest.fail("unexpected termination")):
            (tmp_path / "host" / "cleanup.json").write_text('{"remaining":0,"studioAlive":true}')


async def test_legacy_shutdown_timeout_reaps_the_host_and_fails_the_sample(tmp_path, monkeypatch):
    stopped = asyncio.Event()
    reaped = False
    wait_for = asyncio.wait_for

    async def expire(awaitable, seconds):
        assert seconds == 12
        return await wait_for(awaitable, 0)

    async def wait():
        nonlocal reaped
        await stopped.wait()
        reaped = True
        return 125

    monkeypatch.setattr(asyncio, "wait_for", expire)
    with pytest.raises(TimeoutError):
        async with legacy_host(tmp_path, wait, stopped.set):
            pass
    assert stopped.is_set() and reaped


async def test_native_timeout_drains_its_original_job_waiter(tmp_path, monkeypatch):
    directory = tmp_path / "browser"
    waiting = asyncio.Event()
    exited = asyncio.Event()
    call_count = 0
    wait_for = asyncio.wait_for

    async def compile_host(_):
        (directory / "browser-ready").touch()

    async def expire(awaitable, seconds):
        assert seconds == 12
        task = asyncio.ensure_future(awaitable)
        await wait_for(waiting.wait(), 1)
        return await wait_for(task, 0)

    async def wait():
        nonlocal call_count
        call_count += 1
        waiting.set()
        await exited.wait()
        return 125

    group = SimpleNamespace(launch=lambda *args, **kwargs: None, wait=wait, terminate=exited.set)
    monkeypatch.setattr(native_service, "BrowserReplayGroup", lambda: nullcontext(group))
    monkeypatch.setattr(native_service, "compile_host", compile_host)
    monkeypatch.setattr(asyncio, "wait_for", expire)
    with pytest.raises(TimeoutError):
        async with native_service.paired(directory, "synthetic", "http://127.0.0.1:1"):
            pass
    assert exited.is_set() and call_count == 1


async def test_cancelling_shutdown_propagates_only_after_the_owned_child_is_reaped(tmp_path):
    waiting = asyncio.Event()
    stopped = asyncio.Event()
    reaped = False

    async def wait():
        nonlocal reaped
        waiting.set()
        await stopped.wait()
        reaped = True
        return 125

    async def finish():
        async with legacy_host(tmp_path, wait, stopped.set):
            pass

    task = asyncio.create_task(finish())
    await asyncio.wait_for(waiting.wait(), 1)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await asyncio.wait_for(task, 1)
    assert reaped


def test_legacy_saturation_enables_fault_traces_before_the_child_imports(tmp_path, monkeypatch):
    launched = []
    fake = SimpleNamespace(run=lambda argv, **options: launched.append((argv, options)))
    monkeypatch.setattr(test_hyperagent_saturation, "subprocess", fake)
    test_hyperagent_saturation.test_two_objectives_fill_all_slots_and_publish_only_their_own_results(
        tmp_path
    )
    ((argv, options),) = launched
    assert argv[1:4] == ["-X", "faulthandler", "-m"]
    assert options["check"] and options["timeout"] == 200


def test_native_replay_refuses_an_implicit_debug_executable(monkeypatch):
    monkeypatch.setattr(native_service, "PACKAGED", False)
    with pytest.raises(RuntimeError, match="ZEEK_TEST_PACKAGED=1"):
        native_service.runtime_identity()


@pytest.mark.parametrize("exit_code", [0, 7])
def test_an_early_service_exit_cannot_be_reported_as_orderly_shutdown(
    monkeypatch, tmp_path, exit_code
):
    def launch(command, **kwargs):
        ready = {
            "nonce": command[command.index("--nonce") + 1],
            "endpoint": "http://127.0.0.1:1",
            "pid": 42,
        }
        return nullcontext(
            SimpleNamespace(
                stdin=StringIO(),
                stdout=StringIO("STUDIO_CORE_READY " + json.dumps(ready) + "\n"),
                pid=42,
                poll=lambda: exit_code,
            )
        )

    monkeypatch.setattr(native_service.subprocess, "Popen", launch)
    monkeypatch.setattr(native_service.subprocess, "CREATE_NO_WINDOW", 0, raising=False)
    with pytest.raises(RuntimeError, match="before shutdown"):
        with native_service.launched(tmp_path):
            pass


@pytest.mark.parametrize("missing", ["sqlite_bytes", "default_allocated"])
def test_a_missing_native_allocation_counter_fails_the_sample(missing):
    usage = {"sqlite_bytes": 30, "heap": {"default_committed": 30, "default_allocated": 20}}
    (usage if missing == "sqlite_bytes" else usage["heap"])[missing] = 0
    report = {"memory": usage, "writes": {"dropped": 0}}
    reply = StringIO("STUDIO_CORE_SAMPLE " + json.dumps(report) + "\n")
    with pytest.raises(AssertionError):
        native_service.sample(SimpleNamespace(stdin=StringIO(), stdout=reply))


async def test_process_tree_drops_a_sample_if_a_renderer_exits_during_collection(monkeypatch):
    collected = asyncio.Event()
    reads = iter([{2, 3}, {2}, {2}])

    def members():
        group = next(reads, None)
        if group is None:
            collected.set()
            return {2}
        return group

    def memory(pid):
        if pid == 3:
            return {"WorkingSetSize": 900, "PagefileUsage": 900}
        return {"WorkingSetSize": pid, "PagefileUsage": pid * 2}

    monkeypatch.setattr(native_service, "memory", memory)
    group = SimpleNamespace(pid=2, members=members)
    async with native_service.tree_memory(1, group) as peaks:
        await asyncio.wait_for(collected.wait(), 1)
    assert peaks["WorkingSetSize"] == 3
    assert peaks["PagefileUsage"] == 6


@pytest.mark.parametrize("in_process", [True, False])
async def test_peak_counts_driver_once_at_the_same_instant_as_the_whole_browser_job(
    monkeypatch, in_process
):
    driver = os.getpid()
    service = driver if in_process else driver + 1
    sampled = asyncio.Event()

    def sample(pid):
        if pid == driver + 3:
            sampled.set()
        size = {driver: 100, driver + 1: 40, driver + 2: 10, driver + 3: 8}[pid]
        return {"WorkingSetSize": size, "PagefileUsage": size * 2}

    monkeypatch.setattr(native_service, "memory", sample)
    group = SimpleNamespace(pid=driver + 2, members=lambda: {driver + 2, driver + 3})
    async with native_service.tree_memory(service, group) as peak:
        await asyncio.wait_for(sampled.wait(), 1)
    assert peak["WorkingSetSize"] == (118 if in_process else 58)
    expected = 118 if in_process else 158
    assert peak["with_driver"] == {"WorkingSetSize": expected, "PagefileUsage": expected * 2}


def test_missing_counter_cannot_be_used_for_a_low_service_working_set(monkeypatch):
    monkeypatch.setattr(native_service, "memory", lambda _: {})
    with pytest.raises(RuntimeError, match="unavailable"):
        native_service.required_memory(3)


async def test_live_memory_will_not_count_a_replaced_renderer(monkeypatch):
    driver = os.getpid()
    members = iter([{driver + 1, driver + 2}, {driver + 1}])
    group = SimpleNamespace(pid=driver + 1, members=lambda: next(members))
    monkeypatch.setattr(
        native_service, "memory", lambda _: {"WorkingSetSize": 1, "PagefileUsage": 2}
    )
    with pytest.raises(RuntimeError, match="changed"):
        await native_service.settled_tree_memory(driver, group)


async def test_process_tree_does_not_silently_accept_a_duplicated_service_pid(monkeypatch):
    ready = asyncio.Event()

    def members():
        ready.set()
        return {1, 2}

    monkeypatch.setattr(
        native_service, "memory", lambda _: {"WorkingSetSize": 1, "PagefileUsage": 2}
    )
    group = SimpleNamespace(pid=2, members=members)
    with pytest.raises(RuntimeError, match="counted twice"):
        async with native_service.tree_memory(1, group):
            await asyncio.wait_for(ready.wait(), 1)


@pytest.mark.parametrize("fault", [None, "new-objective", "open", "extra-request"])
async def test_restart_requires_the_last_completed_objective_without_new_requests(fault):
    board = SimpleNamespace(quotes=["first", "second"])
    fixture = SimpleNamespace(count=827)
    observed = []

    def reply(request):
        observed.append((request.method, request.url.path))
        if request.method == "POST":
            assert request.headers["Idempotency-Key"] == "board-19"
            assert json.loads(request.content) == {
                "database_epoch": "original",
                "text": "first\nsecond",
                "execution_settings": {"permission_level": "workspace_full"},
            }
            if fault == "extra-request":
                fixture.count += 1
            identity = "new" if fault == "new-objective" else "saved"
            return httpx.Response(202, json={"objective_id": identity})
        return httpx.Response(200, json={"closure": "open" if fault == "open" else "completed"})

    async with httpx.AsyncClient(
        transport=httpx.MockTransport(reply), base_url="http://127.0.0.1"
    ) as client:
        if fault:
            with pytest.raises(AssertionError):
                await verify_restart(client, board, "original", 19, "saved", fixture)
        else:
            await verify_restart(client, board, "original", 19, "saved", fixture)
    assert observed[0] == ("POST", ROOT + "/objectives")
    if fault != "new-objective":
        assert observed == [("POST", ROOT + "/objectives"), ("GET", ROOT + "/objectives/saved")]
