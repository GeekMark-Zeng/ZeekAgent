"""Offline benchmark guards without starting a service, browser or workload."""

import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest

from tests.benchmarks import native_service
from tests.benchmarks.test_native_endurance import ROOT, verify_restart


def test_native_replay_refuses_an_implicit_debug_executable(monkeypatch):
    monkeypatch.setattr(native_service, "PACKAGED", False)
    with pytest.raises(RuntimeError, match="ZEEK_TEST_PACKAGED=1"):
        native_service.runtime_identity()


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
