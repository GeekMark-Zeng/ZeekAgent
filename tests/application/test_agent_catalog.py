"""Agent source discovery cannot restore obsolete tools or monopolize the writer."""

import asyncio
import threading

from tests.api.test_copy_dispatch import occupied_writer
from tests.api.test_events import app as app
from zeekagent.adapters.engines.runtime.execution.internal.configuration import agent_catalog
from zeekagent.domain.agents import Agent, AgentCreate, AgentPatch


async def test_late_source_scan_cannot_restore_a_replaced_agent_definition(app, monkeypatch):
    service = app.state.agents
    initial = await service.create(
        AgentCreate.model_validate(
            {
                "write_scope": {"scope": "user"},
                "definition": {
                    "name": "reviewer",
                    "type": "main",
                    "description": "Inspect a file.",
                    "system_prompt": "Review only.",
                    "tools": ["read_file"],
                },
            }
        ),
        "reviewer",
    )
    original = Agent.model_validate(initial.body)
    scanned, release = threading.Event(), threading.Event()
    read_sources = agent_catalog.read_sources

    def return_stale_scan(*args):
        observed = read_sources(*args)
        if not scanned.is_set():
            scanned.set()
            assert release.wait(5)
        return observed

    monkeypatch.setattr(agent_catalog, "read_sources", return_stale_scan)
    pending = asyncio.create_task(service.catalog.available(None))
    try:
        assert await asyncio.to_thread(scanned.wait, 5)
        update = original.definition.model_copy(update={"tools": []})
        changed = await service.change(original.id, AgentPatch(definition=update), original.version)
    finally:
        release.set()
    agent = next(item for item in await pending if item.id == original.id)
    assert agent.definition.tools == []
    assert agent == Agent.model_validate(changed.body)
    assert await service.get(original.id) == agent


async def test_unchanged_agent_discovery_can_finish_during_an_independent_write(app):
    catalog = app.state.agents.catalog
    known = await catalog.available(None)
    assert known
    async with occupied_writer(app):
        assert await asyncio.wait_for(catalog.available(None), timeout=2) == known
