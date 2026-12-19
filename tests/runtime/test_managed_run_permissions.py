"""A workspace Run retains its own ceiling independently of the session and coordinator."""

import json
from pathlib import Path

import pytest
from sqlalchemy import select, update

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import install_transport, workspace_session
from tests.runtime.test_replays import create_replay, replay_service
from zeekagent.adapters.engines.langgraph.agent.internal.application.run_retries import (
    RunRetryService,
)
from zeekagent.adapters.engines.langgraph.execution.api.session_permissions import (
    current_permissions,
)
from zeekagent.adapters.engines.runtime.execution.api.model_selection import ModelResolver
from zeekagent.adapters.engines.runtime.execution.api.resources import ResourceService
from zeekagent.adapters.storage.api.run_tables import config_snapshots
from zeekagent.adapters.storage.api.run_tables import runs as run_table
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import TurnCreate, TurnRetry
from zeekagent.domain.tool_permissions import RunExecutionLimit


async def admit(execution, session, permission):
    runs, *_ = execution
    visible = await ResourceService(runs.database).get_session(session)
    turn = TurnCreate(input={"content_blocks": [{"type": "text", "text": "Hello"}]})
    config = await runs.prepare_configuration(visible, turn)
    limit = RunExecutionLimit(
        id="limit-a",
        work_item_id="task-a",
        mandate_id="mandate-a",
        mandate_revision=1,
        permission_level=permission,
    )
    async with runs.database.transaction() as tx:
        saved = await runs.admit_turn(tx, session, turn, prepared=config, execution_limit=limit)
    return await runs.get(saved.body["run_id"])


async def test_readonly_run_rejects_writes_in_writable_session_without_a_work_item_mapping(
    execution, tmp_path
):
    runs, driver, *_ = execution
    project = tmp_path / "project"
    session = await workspace_session(execution, project)
    original = (project / "file.txt").read_bytes()
    requests = install_transport(
        execution, [("write_file", {"path": "file.txt", "content": "changed"})]
    )
    run = await admit(execution, session, "workspace_readonly")
    await driver.execute(await runs.claim("workspace-worker"))
    assert (await ResourceService(runs.database).get_session(session)).permission_level == "full"
    assert (await runs.get(run.id)).execution_limit.permission_level == "workspace_readonly"
    copy, *_ = await services(execution, session)
    assert (
        (project / "file.txt").read_bytes()
        == (Path(copy.root_path) / "file.txt").read_bytes()
        == original
    )
    assert "write_file" not in {item["function"]["name"] for item in requests[0]["tools"]}
    assert not [
        effect for effect in await effect_rows(runs, run.id) if effect["status"] == "succeeded"
    ]


@pytest.mark.parametrize("restart", ["retry", "replay"])
async def test_new_execution_inherits_the_current_limit_and_can_still_read(
    execution, tmp_path, restart
):
    runs, driver, *_ = execution
    project = tmp_path / "project"
    session = await workspace_session(execution, project)
    requests = install_transport(execution, [("read_file", {"path": "file.txt"})])
    source = await admit(execution, session, "workspace_full")
    await driver.execute(await runs.claim("first-worker"))
    source = await runs.get(source.id)
    assert source.status == "succeeded"
    assert (project / "file.txt").read_text().strip() in json.dumps(requests[-1]["messages"])
    updated = source.model_dump(mode="json")
    updated["execution_limit"].update(permission_level="workspace_readonly", mandate_revision=2)
    async with runs.database.transaction() as tx:
        await tx.connection.execute(
            update(run_table).where(run_table.c.id == source.id).values(snapshot_json=updated)
        )
    if restart == "replay":
        service = replay_service(execution)
        point = next(
            item for item in (await service.checkpoints.page(session)).items if item.superstep == 0
        )
        other = await create_replay(service, source, point)
    else:
        service = RunRetryService(runs, None)
        accepted = await service.retry(
            source.turn_id, TurnRetry(retry_of_run_id=source.id), "retry-managed"
        )
        other = await runs.get(accepted.body["run_id"])
    limit = other.execution_limit
    assert (limit.permission_level, limit.mandate_revision) == ("workspace_readonly", 2)
    assert (limit.mandate_id, limit.work_item_id) == (
        source.execution_limit.mandate_id,
        source.execution_limit.work_item_id,
    )
    assert limit.id != source.execution_limit.id
    assert (await runs.configuration(other.id)).execution_limit == limit
    assert (await ResourceService(runs.database).get_session(session)).permission_level == "full"


@pytest.mark.parametrize("damage", ["missing", "both_missing", "other_grant", "widened"])
async def test_a_missing_or_mismatched_run_ceiling_cannot_fall_back_to_the_session(
    execution, tmp_path, damage
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    run = await admit(execution, session, "workspace_readonly")
    value = run.model_dump(mode="json")
    if damage in {"missing", "both_missing"}:
        del value["execution_limit"]
    elif damage == "other_grant":
        value["execution_limit"]["mandate_id"] = "other"
    else:
        value["execution_limit"]["permission_level"] = "full"
    async with runs.database.transaction() as tx:
        if damage == "both_missing":
            configuration = (
                await tx.connection.execute(
                    select(config_snapshots.c.id, config_snapshots.c.snapshot_json)
                    .join(run_table, run_table.c.config_snapshot_id == config_snapshots.c.id)
                    .where(run_table.c.id == run.id)
                )
            ).one()
            snapshot = dict(configuration.snapshot_json)
            del snapshot["execution_limit"]
            await tx.connection.execute(
                update(config_snapshots)
                .where(config_snapshots.c.id == configuration.id)
                .values(snapshot_json=snapshot)
            )
        await tx.connection.execute(
            update(run_table).where(run_table.c.id == run.id).values(snapshot_json=value)
        )
    with pytest.raises(ServiceError) as caught:
        await current_permissions(ModelResolver(runs.database, driver.settings), session, run.id)
    assert caught.value.code == ErrorCode.PERMISSION_DENIED
    assert caught.value.details["reason"] == "run_limit_unverified"
