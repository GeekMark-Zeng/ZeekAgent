"""A mode handoff cannot abandon completed commands that still need publication."""

import pytest

from tests.runtime.test_command_publication import publication as publication
from tests.runtime.test_command_publication import publish
from tests.runtime.test_driver import execution as execution
from zeekagent.application.mode_handoffs import ModeSwitchService
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.mode_handoffs import RunModeSwitch
from zeekagent.persistence.development_repository import require_execution


async def request_switch(execution, source):
    runs, driver, *_ = execution
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    current = await runs.get(source.id)
    await service.request(
        source.id,
        RunModeSwitch(
            expected_version=current.version,
            expected_generation=current.generation,
            target_mode="ultrabuild",
        ),
        current.version,
        "switch",
    )
    await service.advance(source.id)
    return service


async def test_handoff_preserves_source_epoch_until_completed_command_output_is_published(
    execution, publication
):
    f = publication
    command, before, after = await f.command({**f.source, "first.txt": b"new first"})
    service = await request_switch(execution, f.tools.run)
    switch = await service.get(f.tools.run.id)
    assert switch.status == "recovery_required"
    assert switch.target_run_id is None
    async with f.tools.journal.database.engine.connect() as connection:
        await require_execution(connection, f.tools.run.development_id, f.tools.run.id, 1)
    await publish(f, command, before, after, ["first.txt"])
    await service.advance(f.tools.run.id)
    assert (await service.get(f.tools.run.id)).status == "completed"
    assert (f.tools.files.root / "first.txt").read_bytes() == b"new first"


async def test_known_rejection_settles_command_handoff_without_publishing_files(
    execution, publication
):
    f = publication
    command, before, after = await f.command(
        {"first.txt": b"new first", "second.txt": b"outside"}, declared=["first.txt"]
    )
    with pytest.raises(ServiceError, match="outside"):
        await publish(f, command, before, after, ["first.txt"])
    service = await request_switch(execution, f.tools.run)
    assert (await service.get(f.tools.run.id)).status == "completed"
    assert (f.tools.files.root / "first.txt").read_bytes() == b"old first"


async def test_discard_only_command_requires_no_publication_before_handoff(execution, publication):
    f = publication
    await f.command(f.source, declared=[])
    service = await request_switch(execution, f.tools.run)
    assert (await service.get(f.tools.run.id)).status == "completed"
