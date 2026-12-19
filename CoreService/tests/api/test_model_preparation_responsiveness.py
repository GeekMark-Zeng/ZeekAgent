"""Cold local model preparation must leave the live service available to other requests."""

import asyncio
import importlib
import threading

import pytest

from tests.api.test_provider_tests import service as service
from tests.api.test_provider_tests import submit, wait_job
from tests.api.test_run_execution import create_turn, wait_status
from tests.api.test_run_execution import running_service as running_service
from zeekagent.modules.agent.internal.engines.langgraph import driver


async def test_run_status_can_be_read_while_the_execution_graph_is_being_compiled(
    running_service, monkeypatch
):
    _, client, _, session = running_service
    entered, read = threading.Event(), threading.Event()
    observed = []
    prepare = driver.prepare_agent_execution

    def cold_graph(*args, **kwargs):
        entered.set()
        observed.append(read.wait(2))
        return prepare(*args, **kwargs)

    monkeypatch.setattr(driver, "prepare_agent_execution", cold_graph)
    accepted = await create_turn(client, session, "responsive")
    identifier = accepted.json()["run_id"]
    try:
        assert await asyncio.to_thread(entered.wait, 5)
        state = await client.get(f"/api/v1/runs/{identifier}")
        assert state.json()["status"] == "running"
    finally:
        read.set()
    assert (await wait_status(client, identifier, {"failed", "succeeded"}))["status"] == "succeeded"
    assert observed == [True]


@pytest.mark.parametrize("service", ["anthropic_messages"], indirect=True)
async def test_job_status_can_be_read_during_native_structured_adapter_initialization(
    service, monkeypatch
):
    _, client, probe, provider = service
    entered, read = threading.Event(), threading.Event()
    observed = []
    load = importlib.import_module

    def cold_adapter(name, *args, **kwargs):
        # The native provider strategy consults this installed integration even for Anthropic.
        if name == "langchain_openai.chat_models.base" and not entered.is_set():
            entered.set()
            observed.append(read.wait(2))
        return load(name, *args, **kwargs)

    monkeypatch.setattr(importlib, "import_module", cold_adapter)
    accepted = await submit(client, provider)
    identifier = accepted.json()["job_id"]
    try:
        assert await asyncio.to_thread(entered.wait, 8)
        state = await client.get(f"/api/v1/jobs/{identifier}")
        assert state.json()["status"] == "running"
    finally:
        read.set()
    result = (await wait_job(client, identifier))["result"]
    assert result["valid"] and len(probe.calls) == 4
    assert observed == [True]
