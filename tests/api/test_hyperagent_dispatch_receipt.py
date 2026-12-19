"""Dispatch facts for a formal review require the actual, delivered instruction."""

import asyncio

import pytest
from sqlalchemy import select, update

from tests.api.test_hyperagent_dispatch import (
    accepted,
    allow_dispatch,
    dispatch_service,
    register,
    wait_status,
)
from tests.api.test_hyperagent_receiver_instructions import dispatched
from zeekagent.adapters.storage.api.delivery_context import RunDeliveryQueries
from zeekagent.adapters.storage.api.run_tables import runs
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import inputs
from zeekagent.domain.runs import Run


@pytest.mark.parametrize(
    "changed", [None, "different_instruction", "superseded_mandate", "missing_delivery"]
)
async def test_dispatch_receipt_is_bound_to_this_execution_and_its_instruction(tmp_path, changed):
    destination = tmp_path / "project"
    message = f'Inspect "{destination}".'
    proposal = {"workspace_reference": str(destination), "outcome": "Inspect the project."}
    async with dispatch_service(tmp_path, [proposal], hold_execution=True) as (
        app,
        client,
        release,
        started,
        _,
    ):
        await register(client, destination)
        epoch = await allow_dispatch(client)
        goal = await accepted(client, epoch, message, "receipt")
        await asyncio.wait_for(started.wait(), 10)
        (task,) = await dispatched(client, goal, 1)
        database = app.state.connections.business
        async with database.engine.connect() as conn:
            run = Run.model_validate(
                await conn.scalar(select(runs.c.snapshot_json).where(runs.c.id == task["run_id"]))
            )
        if changed:
            changes = {
                "different_instruction": {"client_request_id": "different-instruction"},
                "superseded_mandate": {"mandate_revision": inputs.c.mandate_revision + 1},
                "missing_delivery": {"delivery_state": "pending"},
            }
            async with database.transaction() as tx:
                result = await tx.connection.execute(
                    update(inputs)
                    .where(
                        inputs.c.work_item_id == task["id"], inputs.c.issuer_kind == "coordinator"
                    )
                    .values(**changes[changed])
                )
                assert result.rowcount == 1
        binding = await RunDeliveryQueries(database).registered_workspace(run)
        assert binding and binding["work_item_id"] == task["id"]
        if changed:
            assert "dispatch_receipt" not in binding
        else:
            assert binding["dispatch_receipt"] == {
                "work_item": "dispatched",
                "coordinator_instruction": "delivered",
                "generation": run.generation,
                "destination": "new_session",
            }
        release.set()
        await wait_status(client, run.id, "succeeded")
