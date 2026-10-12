"""Confirmed mode switches become the session choice without changing admitted work."""

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.application.mode_handoffs import ModeSwitchService
from zeekagent.application.resources import ResourceService
from zeekagent.domain.mode_handoffs import RunModeSwitch
from zeekagent.domain.resources import SessionPatch
from zeekagent.domain.runs import RunCancel


async def select_mode(runs, session_id, mode):
    resources = ResourceService(runs.database)
    session = await resources.get_session(session_id)
    await resources.update_session(session_id, SessionPatch(mode=mode), session.version)
    return resources


async def request_switch(runs, driver, source):
    service = ModeSwitchService(runs, driver.connections.saver, driver)
    await service.request(
        source.id,
        RunModeSwitch(
            expected_version=source.version,
            expected_generation=source.generation,
            target_mode="deepbuild",
        ),
        source.version,
        "switch",
    )
    return service


async def test_followup_without_a_mode_switch_keeps_the_session_choice(execution):
    runs, _, session_id, *_ = execution
    resources = await select_mode(runs, session_id, "ultrabuild")

    first = await accept(runs, session_id)
    second = await accept(runs, session_id, "followup")

    assert first.mode == second.mode == "ultrabuild"
    assert (await resources.get_session(session_id)).mode == "ultrabuild"


@pytest.mark.parametrize("claimed", [False, True], ids=["queued", "running"])
async def test_confirmed_mode_switch_is_inherited_without_changing_already_queued_work(
    execution, claimed
):
    runs, driver, session_id, *_ = execution
    resources = await select_mode(runs, session_id, "ultrabuild")
    source = await accept(runs, session_id)
    if claimed:
        source = await runs.claim("source")
    queued = await accept(runs, session_id, "already-queued")
    service = await request_switch(runs, driver, source)
    assert (await resources.get_session(session_id)).mode == "ultrabuild"

    await service.advance(source.id)

    switched = await service.get(source.id)
    assert switched.status == "completed"
    session = await resources.get_session(session_id)
    assert session.mode == "deepbuild"
    assert session.active_run_id is None
    assert (await runs.get(queued.id)).mode == "ultrabuild"
    followup = await accept(runs, session_id, "after-switch")
    assert followup.mode == "deepbuild"
    await service.advance(source.id)
    assert (await resources.get_session(session_id)).version == session.version


async def test_switching_a_queued_run_preserves_another_active_session_execution(execution):
    runs, driver, session_id, *_ = execution
    active = await accept(runs, session_id)
    await runs.claim("active")
    resources = await select_mode(runs, session_id, "ultrabuild")
    source = await accept(runs, session_id, "queued")
    service = await request_switch(runs, driver, source)

    await service.advance(source.id)

    assert (await service.get(source.id)).status == "completed"
    session = await resources.get_session(session_id)
    assert session.mode == "deepbuild"
    assert session.active_run_id == active.id
    assert (await runs.get(active.id)).status == "running"


async def test_failed_switch_keeps_the_session_choice(execution):
    runs, driver, session_id, *_ = execution
    resources = await select_mode(runs, session_id, "ultrabuild")
    source = await accept(runs, session_id)
    service = await request_switch(runs, driver, source)
    await runs.cancel(
        source.id,
        RunCancel(expected_version=source.version, expected_generation=source.generation),
        source.version,
        "cancel",
    )

    await service.advance(source.id)

    assert (await service.get(source.id)).status == "failed"
    assert (await resources.get_session(session_id)).mode == "ultrabuild"


async def test_mode_inheritance_rolls_back_with_an_uncommitted_handoff(execution, monkeypatch):
    import zeekagent.application.mode_handoff_commit as commit

    runs, driver, session_id, *_ = execution
    resources = await select_mode(runs, session_id, "ultrabuild")
    source = await accept(runs, session_id)
    service = await request_switch(runs, driver, source)
    before = await resources.get_session(session_id)

    async def fail_commit(*args, **kwargs):
        raise OSError("Simulated handoff commit failure")

    monkeypatch.setattr(commit, "save_switch", fail_commit)
    with pytest.raises(OSError, match="handoff commit failure"):
        await service.advance(source.id)

    assert (await resources.get_session(session_id)) == before
    assert (await service.get(source.id)).status == "preparing"
    assert (await runs.get(source.id)).status == "queued"
