"""A stable successful file operation is reused without repeating its effect."""

from pathlib import Path

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, resolve_file_scope, services
from tests.runtime.test_file_tools import workspace_session
from zeekagent.adapters.engines.langgraph.execution.internal.application.file_mutations import (
    FileMutationCall,
    FileMutationService,
)
from zeekagent.adapters.engines.langgraph.execution.internal.application.operations import (
    OperationService,
)
from zeekagent.adapters.filesystem.internal.integrations.file_reads import ReadOnlyFiles
from zeekagent.adapters.filesystem.internal.integrations.file_writes import FileWrites
from zeekagent.adapters.filesystem.internal.persistence.workspace_git import CaptureControl
from zeekagent.adapters.storage.internal.application.execution import ExecutionJournal
from zeekagent.adapters.storage.internal.persistence.blobs import content_digest
from zeekagent.domain.errors import ErrorCode, ServiceError


@pytest.mark.parametrize("changed_request", [False, True])
@pytest.mark.parametrize("tool", ["write_file", "copy_source", "delete_directory"])
async def test_stable_file_call_never_overwrites_later_user_edits(
    execution, tmp_path, changed_request, tool
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    await accept(runs, session)
    run = await runs.claim("worker")
    await resolve_file_scope(runs, run)
    invocation = await ExecutionJournal(runs.database).begin_invocation(
        run.id, run.generation, "file-test"
    )
    copy, copies, _ = await services(execution, session)
    service = FileMutationService(
        OperationService(runs.database, copies.artifacts),
        driver.settings,
        FileWrites(ReadOnlyFiles(Path(copy.root_path)), copies.store),
        run,
        invocation.id,
    )

    async def authorized():
        assert (await runs.get(run.id)).status == "running"

    async def started():
        pass

    args = {"path": "new.txt", "content": "first"}
    if tool == "copy_source":
        tool = "write_file"
        (Path(copy.root_path) / "source.txt").write_bytes(b"first")
        args = {
            "path": "new.txt",
            "source_path": "source.txt",
            "source_digest": content_digest(b"first"),
        }
    if tool == "delete_directory":
        (Path(copy.root_path) / "removed").mkdir()
        (Path(copy.root_path) / "removed/file.txt").write_text("delete once")
        args = {"path": "removed"}
    result = await service.execute(
        tool,
        args,
        copy,
        FileMutationCall("one-call"),
        CaptureControl(10),
        authorized,
        started,
    )
    (Path(copy.root_path) / "new.txt").write_text("user edit")
    if "source_path" in args:
        (Path(copy.root_path) / "source.txt").unlink()
    if tool == "delete_directory":
        (Path(copy.root_path) / "removed").mkdir()
        (Path(copy.root_path) / "removed/file.txt").write_text("recreated by user")
    if changed_request:
        with pytest.raises(ServiceError) as error:
            await service.execute(
                tool,
                {**args, "path": "other"},
                copy,
                FileMutationCall("one-call"),
                CaptureControl(10),
                authorized,
                started,
            )
        assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    else:
        replay = await service.execute(
            tool,
            args,
            copy,
            FileMutationCall("one-call"),
            CaptureControl(10),
            authorized,
            started,
        )
        assert replay == result
    assert (Path(copy.root_path) / "new.txt").read_text() == "user edit"
    if tool == "delete_directory":
        assert (Path(copy.root_path) / "removed/file.txt").read_text() == "recreated by user"
    assert len(await effect_rows(runs, run.id)) == 1
