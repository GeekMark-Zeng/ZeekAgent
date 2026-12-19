"""Hold a real validation admission between a reader's first observation and its return."""

import asyncio

from sqlalchemy.ext.asyncio import AsyncConnection

from tests.runtime.test_driver import execution as execution
from tests.runtime.test_validation_reuse import validation_run


async def test_a_new_isolated_command_never_appears_as_a_source_writer(
    execution, tmp_path, monkeypatch
):
    processes = execution[1].processes
    launch, execute = processes.launch, AsyncConnection.execute
    samples = []

    async def interleaved(
        operation, run, attempt_id, argv, cwd, seconds, authorize, *args, **kwargs
    ):
        owner = asyncio.current_task()
        release = asyncio.Event()
        process = None
        armed = True
        copy_id = operation.execution_context.working_copy_id

        async def hold():
            await release.wait()
            await authorize()

        async def overlap(connection, statement, *params, **options):
            nonlocal process, armed
            result = await execute(connection, statement, *params, **options)
            if armed and asyncio.current_task() == owner and getattr(statement, "is_select", False):
                armed = False
                process = await launch(
                    operation, run, attempt_id, argv, cwd, seconds, hold, *args, **kwargs
                )
            return result

        try:
            with monkeypatch.context() as patch:
                patch.setattr(AsyncConnection, "execute", overlap)
                samples.append(await processes.source_writer_ids(copy_id))
            assert process is not None and process.id in processes.active
            samples.append(await processes.source_writer_ids(copy_id))
            return process
        finally:
            release.set()

    monkeypatch.setattr(processes, "launch", interleaved)
    await validation_run(execution, tmp_path, monkeypatch, command="check")
    assert samples == [[], []]
