"""All verification paths consume one idempotent development repair allowance."""

import pytest

from tests.persistence.test_module_pipeline import development
from tests.persistence.test_transactions import connections as connections
from tests.persistence.test_transactions import database as database
from zeekagent.adapters.storage.internal.persistence.development_repository import (
    get_development,
    save,
)
from zeekagent.adapters.storage.internal.persistence.repair_budget import reserve_repair
from zeekagent.domain.errors import ServiceError


async def test_module_and_final_repairs_share_an_allowance_without_charging_replay(database):
    identifier = await development(database)
    async with database.transaction() as transaction:
        legacy = await get_development(transaction.connection, identifier)
        await save(transaction.connection, legacy, verification_policy=None)
        await reserve_repair(transaction.connection, identifier, "module:one", 2)
        await reserve_repair(transaction.connection, identifier, "module:one", 2)
        await reserve_repair(transaction.connection, identifier, "final:two", 2)
    with pytest.raises(ServiceError, match="repair budget"):
        async with database.transaction() as transaction:
            await reserve_repair(transaction.connection, identifier, "new-run:three", 3)
