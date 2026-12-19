"""Environment hints are observed capabilities, never cached execution authority."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

from langchain.agents.middleware import ModelRequest
from langchain_core.language_models.fake_chat_models import FakeListChatModel
from langchain_core.tools import StructuredTool

from zeekagent.adapters.engines.langgraph.agent.internal.planning.execution_preflight import (
    ExecutionPreflight,
)


def command_tool(name):
    return StructuredTool.from_function(lambda: "unused", name=name, description="A test tool.")


def source(tmp_path, mode="trusted_local"):
    return SimpleNamespace(
        configuration=SimpleNamespace(execution_mode=mode, model_binding=None),
        observer=SimpleNamespace(context_diagnostics=[]),
        files=SimpleNamespace(root=tmp_path),
        settings=SimpleNamespace(data_dir=tmp_path),
        processes=SimpleNamespace(browser_host=object()),
    )


async def test_preflight_explains_native_limits_before_the_first_model_call(tmp_path, monkeypatch):
    from zeekagent.adapters.engines.langgraph.agent.internal.planning import (
        execution_preflight as module,
    )

    probe = AsyncMock()
    monkeypatch.setattr(module, "probe_workspace_isolation", probe)
    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.setattr(module, "runtime_inventory", lambda: {"node": "found", "python": "found"})
    owner = source(tmp_path)
    request = ModelRequest(
        model=FakeListChatModel(responses=[]), messages=[], tools=[command_tool("run_validation")]
    )
    result = await ExecutionPreflight().apply(owner, request)
    diagnostic = owner.observer.context_diagnostics[0]
    assert diagnostic.code == "execution_environment_preflight"
    assert diagnostic.details["native_isolation"] == "available"
    assert diagnostic.details["programs"] == {"node": "found", "python": "found"}
    assert "host_loopback" in str(result.system_message)
    assert "not proof" in str(result.system_message)
    assert [tool.name for tool in result.tools] == ["run_validation"]
    probe.assert_awaited_once_with(tmp_path)


async def test_failed_backend_probe_removes_validation_without_granting_host_access(
    tmp_path, monkeypatch
):
    from zeekagent.adapters.engines.langgraph.agent.internal.planning import (
        execution_preflight as module,
    )

    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.setattr(
        module,
        "probe_workspace_isolation",
        AsyncMock(side_effect=OSError("Native isolation missing.")),
    )
    monkeypatch.setattr(module, "runtime_inventory", lambda: {})
    owner = source(tmp_path)
    request = ModelRequest(
        model=FakeListChatModel(responses=[]),
        messages=[],
        tools=[command_tool("run_validation"), command_tool("run_shell")],
    )
    result = await ExecutionPreflight().apply(owner, request)
    assert [tool.name for tool in result.tools] == ["run_shell"]
    assert "Native isolation missing." in str(result.system_message)
    assert "no host fallback" in str(result.system_message)
    assert owner.observer.context_diagnostics[0].severity == "warning"


async def test_cached_host_inventory_cannot_restore_tools_removed_by_live_policy(
    tmp_path, monkeypatch
):
    from zeekagent.adapters.engines.langgraph.agent.internal.planning import (
        execution_preflight as module,
    )

    probe = AsyncMock()
    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.setattr(module, "probe_workspace_isolation", probe)
    monkeypatch.setattr(module, "runtime_inventory", lambda: {"node": "found"})
    owner, preflight = source(tmp_path), ExecutionPreflight()
    request = ModelRequest(
        model=FakeListChatModel(responses=[]), messages=[], tools=[command_tool("run_validation")]
    )
    await preflight.apply(owner, request)
    result = await preflight.apply(owner, request.override(tools=[]))
    assert result.tools == []
    assert result.system_message is None
    assert owner.observer.context_diagnostics == []
    probe.assert_awaited_once()


async def test_container_environment_does_not_advertise_the_host_toolchain(tmp_path, monkeypatch):
    from zeekagent.adapters.engines.langgraph.agent.internal.planning import (
        execution_preflight as module,
    )

    def forbidden():
        raise AssertionError("The host inventory is irrelevant to a container.")

    monkeypatch.setattr(module, "runtime_inventory", forbidden)
    probe = AsyncMock()
    monkeypatch.setattr(module, "probe_workspace_isolation", probe)
    owner = source(tmp_path, "isolated")
    result = await ExecutionPreflight().apply(
        owner,
        ModelRequest(
            model=FakeListChatModel(responses=[]), messages=[], tools=[command_tool("run_shell")]
        ),
    )
    assert owner.observer.context_diagnostics[0].details["programs"] == "container_not_probed"
    assert "container" in str(result.system_message)
    probe.assert_not_awaited()


async def test_new_browser_capability_is_probed_before_advertising_cached_environment(
    tmp_path, monkeypatch
):
    from zeekagent.adapters.browser.api import browser_sdk_capability as browser
    from zeekagent.adapters.engines.langgraph.agent.internal.planning import (
        execution_preflight as module,
    )

    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.setattr(module, "probe_workspace_isolation", AsyncMock())
    monkeypatch.setattr(module, "runtime_inventory", lambda: {})
    probe = AsyncMock(side_effect=OSError("Browser runtime unavailable."))
    monkeypatch.setattr(browser, "probe_browser_sdk", probe)
    owner, preflight = source(tmp_path), ExecutionPreflight()
    request = ModelRequest(
        model=FakeListChatModel(responses=[]), messages=[], tools=[command_tool("run_validation")]
    )
    await preflight.apply(owner, request)
    result = await preflight.apply(
        owner, request.override(tools=[command_tool("run_validation"), command_tool("run_browser")])
    )
    assert probe.await_count == 2
    assert [tool.name for tool in result.tools] == ["run_validation"]
    assert owner.observer.context_diagnostics[0].severity == "warning"


async def test_unpaired_chromium_does_not_hide_explicitly_available_webkit(tmp_path, monkeypatch):
    from zeekagent.adapters.browser.api import browser_sdk_capability as browser
    from zeekagent.adapters.engines.langgraph.agent.internal.planning import (
        execution_preflight as module,
    )

    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.setattr(module, "probe_workspace_isolation", AsyncMock())
    monkeypatch.setattr(module, "runtime_inventory", lambda: {})
    monkeypatch.setattr(
        browser, "probe_browser_sdk", AsyncMock(side_effect=[OSError("Unpaired"), None])
    )
    owner = source(tmp_path)
    result = await ExecutionPreflight().apply(
        owner,
        ModelRequest(
            model=FakeListChatModel(responses=[]), messages=[], tools=[command_tool("run_browser")]
        ),
    )
    assert [tool.name for tool in result.tools] == ["run_browser"]
    assert (
        owner.observer.context_diagnostics[0].details["browser_control"]
        == "playwright_sdk_webkit_explicit_only"
    )
    assert any(
        "engine='webkit'" in block.get("text", "") for block in result.system_message.content_blocks
    )


async def test_prepared_browser_observation_respects_removed_tools_and_the_live_role(
    tmp_path, monkeypatch
):
    from zeekagent.adapters.browser.api import browser_sdk_capability
    from zeekagent.adapters.engines.langgraph.agent.internal.planning import (
        execution_preflight as module,
    )

    owner = source(tmp_path)
    tool = command_tool("run_browser")
    owner.tools = [tool]
    owner.agent_policy = SimpleNamespace(
        current_limit=AsyncMock(return_value=SimpleNamespace(allowed_tools=[]))
    )
    started, finish = asyncio.Event(), asyncio.Event()

    async def observe(*args, **kwargs):
        started.set()
        await finish.wait()

    probe = AsyncMock(side_effect=observe)
    monkeypatch.setattr(module.sys, "platform", "win32")
    monkeypatch.setattr(module, "probe_workspace_isolation", AsyncMock())
    monkeypatch.setattr(module, "runtime_inventory", lambda: {})
    monkeypatch.setattr(browser_sdk_capability, "probe_browser_sdk", probe)
    preflight = ExecutionPreflight()
    request = ModelRequest(model=FakeListChatModel(responses=[]), messages=[], tools=[])
    async with preflight.preparing(owner):
        assert (await preflight.apply(owner, request)).tools == []
    probe.assert_not_awaited()
    owner.agent_policy.current_limit.return_value = None
    async with preflight.preparing(owner):
        await asyncio.wait_for(started.wait(), 2)
        assert (await preflight.apply(owner, request)).tools == []
        assert owner.observer.context_diagnostics == []
        finish.set()
        result = await preflight.apply(owner, request.override(tools=[tool]))
    assert [entry.name for entry in result.tools] == ["run_browser"]
    probe.assert_awaited_once()


async def test_cancelling_one_preflight_cannot_cancel_another_workspaces_check(
    tmp_path, monkeypatch
):
    import threading

    import pytest

    from zeekagent.adapters.engines.langgraph.agent.internal.planning import execution_preflight

    loop = asyncio.get_running_loop()
    started = asyncio.Event()
    release = threading.Event()
    probe = AsyncMock()

    def inventory():
        loop.call_soon_threadsafe(started.set)
        assert release.wait(5)
        return {"python": "found"}

    monkeypatch.setattr(execution_preflight, "runtime_inventory", inventory)
    monkeypatch.setattr(execution_preflight, "probe_workspace_isolation", probe)
    monkeypatch.setattr(execution_preflight.sys, "platform", "win32")
    first = asyncio.create_task(execution_preflight.observe_environment(source(tmp_path), False))
    try:
        await asyncio.wait_for(started.wait(), 2)
        second = asyncio.create_task(
            execution_preflight.observe_environment(source(tmp_path / "other"), False)
        )
        await asyncio.sleep(0)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
    finally:
        release.set()
    _, result = await second
    assert result["programs"] == {"python": "found"}
    probe.assert_awaited_once_with(tmp_path / "other")
