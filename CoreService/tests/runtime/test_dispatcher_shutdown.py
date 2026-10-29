"""Shutdown joins business finalization after native execution has released its control."""

import asyncio

from sqlalchemy import insert, select

from tests.api.test_run_execution import wait_status
from tests.api.test_workflow_runs import approval_document as approval_document
from tests.api.test_workflow_runs import document as document
from tests.api.test_workflow_runs import start
from tests.api.test_workflow_runs import workflow_api as workflow_api
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.modules.service.internal.runtime.dispatcher import RunDispatcher
from zeekagent.modules.storage.internal.persistence.tables import service_meta


async def test_shutdown_during_agent_preparation_does_not_dispatch_a_model(execution, monkeypatch):
    from zeekagent.modules.agent.internal.runtime import replay as replay

    runs, driver, session, requests, *_ = execution
    prepare = replay.configure_replay_observer

    async def stop_before_control(*args, **kwargs):
        await prepare(*args, **kwargs)
        driver.stopping = True

    monkeypatch.setattr(replay, "configure_replay_observer", stop_before_control)
    run = await accept(runs, session)
    await driver.execute(await runs.claim("shutdown"))
    assert (await runs.get(run.id)).status == "recovery_required"
    assert requests == []


async def test_shutdown_during_workflow_preparation_does_not_start_nodes(
    workflow_api, approval_document, monkeypatch
):
    from zeekagent.modules.agent.internal.runtime import workflow_driver as workflow_driver

    app, client = workflow_api
    read = workflow_driver.read_continuation

    async def stop_before_control(*args, **kwargs):
        result = await read(*args, **kwargs)
        app.state.dispatcher.driver.stopping = True
        return result

    monkeypatch.setattr(workflow_driver, "read_continuation", stop_before_control)
    _, _, accepted = await start(client, approval_document)
    run = await wait_status(
        client, accepted["run_id"], {"recovery_required", "waiting_input", "failed"}
    )
    assert run["status"] == "recovery_required"
    assert run["checkpoint_ref"] is None
    assert (await client.get(f"/api/v1/runs/{run['id']}/questions")).json()["items"] == []


async def test_shutdown_finishes_an_uncontrolled_business_boundary(execution, monkeypatch):
    runs, driver, session, *_ = execution
    entered, release = asyncio.Event(), asyncio.Event()

    async def finalize(claimed):
        async with runs.database.transaction() as transaction:
            await transaction.connection.execute(
                insert(service_meta).values(key="shutdown_boundary", value_json=claimed.id)
            )
            entered.set()
            await release.wait()

    monkeypatch.setattr(driver, "execute", finalize)
    dispatcher = RunDispatcher(runs, driver, max_workers=1)
    await dispatcher.start()
    run = await accept(runs, session)
    dispatcher.notify()
    try:
        await asyncio.wait_for(entered.wait(), 3)
        stop = asyncio.create_task(dispatcher.stop())
        # Stop reaches the worker before the current business transaction is released.
        await dispatcher.loop_task
        await asyncio.sleep(0)
        release.set()
        await asyncio.wait_for(stop, 3)
        async with runs.database.engine.connect() as connection:
            saved = await connection.scalar(
                select(service_meta.c.value_json).where(service_meta.c.key == "shutdown_boundary")
            )
        assert saved == run.id
    finally:
        release.set()
        await dispatcher.stop()
