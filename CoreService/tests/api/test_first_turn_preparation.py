"""First-turn admission can overlap native imports with the wait for a worker."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from tests.api.test_hyperagent_dispatch import allow_dispatch, dispatch_service, register, task_rows
from tests.api.test_hyperagent_objectives import ROOT, key
from tests.api.test_hyperagent_planning import accepted


@pytest.mark.parametrize("source", ["ordinary", "coordinator"])
async def test_committed_first_turn_prepares_its_native_model_before_worker_claim(
    tmp_path, monkeypatch, source
):
    directory = tmp_path / "ledger"
    plans = [{"outcome": "Inspect the ledger", "workspace_reference": str(directory)}]
    async with dispatch_service(tmp_path, plans) as (app, client, _, invoked, _):
        await register(client, directory)
        monkeypatch.setattr(app.state.runs, "claim", AsyncMock(return_value=None))
        prepared = []
        monkeypatch.setattr(
            app.state.runs,
            "prepare_model_import",
            lambda binding: prepared.append(binding.model_ref),
        )
        if source == "ordinary":
            reply = await client.post(
                "/api/v1/sessions",
                headers=key("ordinary-first"),
                json={
                    "workspace_id": None,
                    "execution_mode": "trusted_local",
                    "input": {"content_blocks": [{"type": "text", "text": "Inspect the ledger."}]},
                },
            )
            assert reply.status_code == 201, reply.text
            run = reply.json()["run"]["run_id"]
        else:
            epoch = await allow_dispatch(client)
            goal = await accepted(client, epoch, f'Inspect "{directory}".', "managed-first")
            async with asyncio.timeout(8):
                while True:
                    changed = app.state.connections.business.events_committed
                    rows = await task_rows(client, goal)
                    if rows and rows[0]["state"] == "dispatched":
                        break
                    await changed.wait()
            run = (await client.get(f"{ROOT}/tasks/{rows[0]['id']}")).json()["run_id"]
        assert (await client.get(f"/api/v1/runs/{run}")).json()["status"] == "queued"
        assert prepared == ["first/test-model"] and not invoked.is_set()
