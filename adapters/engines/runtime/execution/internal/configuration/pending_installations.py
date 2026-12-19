"""Exclude renamed installation directories until their catalog publication is committed."""

import asyncio
import os
from pathlib import Path

from sqlalchemy import select

from zeekagent.adapters.engines.runtime.execution.internal.configuration.skill_discovery import (
    SkillDiscovery,
)
from zeekagent.adapters.storage.api.installation_tables import installation_plans
from zeekagent.adapters.storage.api.transactions import Database


async def exclude_pending_skills(database: Database, discovered: SkillDiscovery) -> None:
    async with database.engine.connect() as connection:
        values = list(
            await connection.scalars(
                select(installation_plans.c.payload_json).where(
                    installation_plans.c.kind == "skill",
                    installation_plans.c.status != "completed",
                    installation_plans.c.job_id.is_not(None),
                )
            )
        )
    pending = {
        os.path.normcase(value["target_root"]): value["prepared"]
        for value in values
        if value.get("prepared")
    }
    if not pending:
        return

    def owned(path: Path, expected: dict[str, str]) -> bool:
        try:
            info = path.stat(follow_symlinks=False)
            return (str(info.st_dev), str(info.st_ino)) == (expected["device"], expected["inode"])
        except OSError:
            return False

    keep = []
    for source in discovered.skills:
        expected = pending.get(os.path.normcase(str(source.directory)))
        if expected is None or not await asyncio.to_thread(owned, source.directory, expected):
            keep.append(source)
    discovered.skills = keep
