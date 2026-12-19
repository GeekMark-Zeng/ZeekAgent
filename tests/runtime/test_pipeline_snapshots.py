"""Pipeline evidence retains immutable contents and detects actual copy changes."""

from pathlib import Path

from sqlalchemy import select

from tests.persistence.test_workspace_capture import init_git, native
from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_tools import workspace_session
from zeekagent.adapters.engines.langgraph.agent.internal.tasks.pipeline_snapshots import (
    PipelineSnapshots,
)
from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import FileToolMiddleware
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.event_projection import (
    GraphEventProjection,
)
from zeekagent.adapters.engines.langgraph.execution.internal.runtime.model_observer import (
    ModelObserver,
)
from zeekagent.adapters.storage.internal.persistence.operation_tables import retention_pins


async def prepare_snapshots(execution, project):
    runs, driver, *_ = execution
    session = await workspace_session(execution, project)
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
    return runs, run, tools, PipelineSnapshots(tools)


async def test_pipeline_snapshots_detect_changes_and_keep_run_owned_immutable_evidence(
    execution, tmp_path
):
    runs, run, tools, snapshots = await prepare_snapshots(execution, tmp_path / "project")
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


async def test_parent_commit_preserves_subdirectory_acceptance_until_a_workspace_file_changes(
    execution, tmp_path
):
    init_git(tmp_path)
    note = tmp_path / "outside-the-workspace.txt"
    note.write_text("first", encoding="utf-8")
    native(tmp_path, "add", "--", note.name)
    native(tmp_path, "commit", "-m", "First parent version")
    *_, tools, snapshots = await prepare_snapshots(execution, tmp_path / "project")
    before = await snapshots.capture(fenced=True)
    note.write_text("second", encoding="utf-8")
    native(tmp_path, "add", "--", note.name)
    native(tmp_path, "commit", "-m", "Change only a sibling of the workspace")
    after = await snapshots.capture()
    assert after["digest"] == before["digest"]
    assert after["snapshot_id"] == before["snapshot_id"]
    copy = await tools.copy()
    (Path(copy.root_path) / "file.txt").write_text("Updated in this workspace.", encoding="utf-8")
    changed = await snapshots.capture(fenced=True)
    assert changed["digest"] != before["digest"] and changed["snapshot_id"] != before["snapshot_id"]
    assert await snapshots.changed(before, changed) == ["file.txt"]
