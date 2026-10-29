"""Checkpoint lookup verifies state identity even when a reference names a shared thread."""

import pytest

from tests.runtime.test_driver import accept
from tests.runtime.test_driver import execution as execution
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.modules.agent.internal.application.checkpoints import CheckpointService


async def test_lookup_rejects_cross_run_forgery_and_expired_checkpoint(execution):
    runs, driver, session, *_ = execution
    accepted = await accept(runs, session)
    await driver.execute(await runs.claim("worker"))
    first = await runs.get(accepted.id)
    service = CheckpointService(runs.database, driver.connections.saver)
    saved = await service.owned(first, first.checkpoint_ref)
    assert saved.checkpoint["channel_values"]["run_id"] == first.id
    forged = first.model_copy(update={"id": "another-run"})
    with pytest.raises(ServiceError) as error:
        await service.owned(forged, first.checkpoint_ref)
    assert error.value.code == ErrorCode.DEPENDENCY_CONFLICT
    with pytest.raises(ServiceError) as error:
        await service.owned(
            first, first.checkpoint_ref.model_copy(update={"checkpoint_id": "expired"})
        )
    assert error.value.code == ErrorCode.CHECKPOINT_EXPIRED
