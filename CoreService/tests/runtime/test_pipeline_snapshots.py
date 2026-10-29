"""Pipeline evidence retains immutable contents and detects actual copy changes."""

from pathlib import Path

from sqlalchemy import select

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from zeekagent.modules.agent.internal.runtime.file_tools import FileToolMiddleware
from zeekagent.modules.agent.internal.runtime.pipeline_snapshots import PipelineSnapshots
from zeekagent.modules.execution.internal.runtime.event_projection import GraphEventProjection
from zeekagent.modules.execution.internal.runtime.model_observer import ModelObserver
from zeekagent.modules.storage.internal.persistence.operation_tables import retention_pins


async def test_pipeline_snapshots_detect_changes_and_keep_run_owned_immutable_evidence(
    execution, tmp_path
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    await accept(runs, session)
    run = await runs.claim("snapshot")
    invocation = await driver.journal.begin_invocation(run.id, run.generation, "snapshot")
    observer = ModelObserver(driver.journal, invocation.id)
    tools = FileToolMiddleware(
        run,
        await runs.configuration(run.id),
        driver.settings,
        observer,
        GraphEventProjection(observer),
        driver.processes,
        driver.credentials,
    )
    await tools.prepare()
    snapshots = PipelineSnapshots(tools)
    before = await snapshots.capture()
    copy = await tools.copy()
    (Path(copy.root_path) / "new.py").write_text("value = 1\n")
    after = await snapshots.capture()
    assert before["digest"] != after["digest"]
    assert await snapshots.changed(before, after) == ["new.py"]
    assert "new.py" not in {file.path for file in (await snapshots.manifest(before)).files}
    assert "new.py" in {file.path for file in (await snapshots.manifest(after)).files}
    assert await snapshots.capture() == after
    async with runs.database.engine.connect() as connection:
        protected = list(
            (
                await connection.scalars(
                    select(retention_pins.c.target_id).where(
                        retention_pins.c.owner_kind == "run",
                        retention_pins.c.owner_id == run.id,
                        retention_pins.c.target_kind == "snapshot",
                    )
                )
            ).all()
        )
    assert set(protected) == {before["snapshot_id"], after["snapshot_id"]}
