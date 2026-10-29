"""Read the frozen configuration of an existing run without constructing a driver."""

from sqlalchemy import select

from zeekagent.domain.runs import RunConfiguration
from zeekagent.modules.storage.internal.persistence.run_repository import run_row
from zeekagent.modules.storage.internal.persistence.run_tables import config_snapshots
from zeekagent.modules.storage.internal.persistence.transactions import Database


async def read_run_configuration(database: Database, run_id: str) -> RunConfiguration:
    async with database.engine.connect() as connection:
        row = await run_row(connection, run_id)
        value = await connection.scalar(
            select(config_snapshots.c.snapshot_json).where(
                config_snapshots.c.id == row["config_snapshot_id"]
            )
        )
    return RunConfiguration.model_validate(value)
