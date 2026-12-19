"""Exercise the commit-to-owner handoff without permitting orphaned source writers."""

import asyncio
import sys
from contextlib import asynccontextmanager

from tests.api.test_operations import app as app
from tests.api.test_operations import running as running
from zeekagent.adapters.engines.langgraph.execution.internal.application import processes as module
from zeekagent.domain.operations import ExecutionContext


async def test_writer_waits_for_its_launch_to_publish_ownership(
    app, running, tmp_path, monkeypatch
):
    service = app.state.processes
    op = await app.state.operations.register(
        "writer-start",
        {"tool": "test_command"},
        {"path": "version.txt"},
        ExecutionContext(mode="trusted_local", working_copy_id="versioned"),
        run_id=running.id,
        generation=running.generation,
    )
    committed = asyncio.Event()
    publish = asyncio.Event()
    pending = asyncio.Event()
    ready = asyncio.Event()
    seen = asyncio.Event()
    emit = module.process_event
    transaction = service.database.transaction
    observe = service.source_writer_ids

    async def on_event(tx, resource, *args, **kwargs):
        await emit(tx, resource, *args, **kwargs)
        if resource.status == "starting":
            pending.set()

    @asynccontextmanager
    async def delay():
        async with transaction() as tx:
            yield tx
        if pending.is_set() and asyncio.current_task() is job:
            committed.set()
            await publish.wait()

    async def readers(copy_id):
        live = await observe(copy_id)
        if live:
            seen.set()
        return live

    async def authorize():
        await ready.wait()

    monkeypatch.setattr(module, "process_event", on_event)
    monkeypatch.setattr(service.database, "transaction", delay)
    monkeypatch.setattr(service, "source_writer_ids", readers)
    job = asyncio.create_task(
        service.launch(
            op,
            running,
            "writing",
            [
                sys.executable,
                "-c",
                "from pathlib import Path; Path('version.txt').write_text('written')",
            ],
            tmp_path,
            5,
            authorize,
        )
    )
    try:
        await asyncio.wait_for(committed.wait(), 5)
        waiter = asyncio.create_task(service.wait_writers("versioned"))
        await asyncio.wait_for(seen.wait(), 5)
        publish.set()
        process = await job
        ready.set()
        await asyncio.wait_for(waiter, 5)
        assert (tmp_path / "version.txt").read_text() == "written"
        assert (await service.wait(process.id)).status == "exited"
    finally:
        publish.set()
        ready.set()
        await job
        await service.wait_run(running.id)
