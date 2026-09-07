"""A stable successful file operation is reused without repeating its effect."""

from pathlib import Path

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from tests.runtime.test_file_mutations import effect_rows, services
from tests.runtime.test_file_tools import workspace_session
from zeekagent.application.execution import ExecutionJournal
from zeekagent.application.file_mutations import FileMutationCall, FileMutationService
from zeekagent.application.operations import OperationService
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.integrations.file_reads import ReadOnlyFiles
from zeekagent.integrations.file_writes import FileWrites
from zeekagent.persistence.workspace_git import CaptureControl


@pytest.mark.parametrize("changed_request", [False, True])
async def test_stable_file_call_never_overwrites_later_user_edits(
    execution, tmp_path, changed_request
):
    runs, driver, *_ = execution
    session = await workspace_session(execution, tmp_path / "project")
    await accept(runs, session)
    run = await runs.claim("worker")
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
    result = await service.execute(
        "write_file",
        args,
        copy,
        FileMutationCall("one-call"),
        CaptureControl(10),
        authorized,
        started,
    )
    (Path(copy.root_path) / "new.txt").write_text("user edit")
    if changed_request:
        with pytest.raises(ServiceError) as error:
            await service.execute(
                "write_file",
                {**args, "content": "other"},
                copy,
                FileMutationCall("one-call"),
                CaptureControl(10),
                authorized,
                started,
            )
        assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    else:
        replay = await service.execute(
            "write_file",
            args,
            copy,
            FileMutationCall("one-call"),
            CaptureControl(10),
            authorized,
            started,
        )
        assert replay == result
    assert (Path(copy.root_path) / "new.txt").read_text() == "user edit"
    assert len(await effect_rows(runs, run.id)) == 1
