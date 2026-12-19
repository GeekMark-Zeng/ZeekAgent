"""Read task-owned live strategy controls separately from frozen execution permissions."""

from typing import TYPE_CHECKING, Any

from zeekagent.adapters.storage.api.development_repository import get_development
from zeekagent.adapters.storage.api.verification_policy import review_usage

if TYPE_CHECKING:
    from zeekagent.adapters.engines.langgraph.agent.internal.tools.file_tools import (
        FileToolMiddleware,
    )


async def task_policy(parent: "FileToolMiddleware") -> dict[str, Any]:
    identifier = parent.configuration.development_id
    if identifier is None:
        return {}
    async with parent.journal.database.engine.connect() as connection:
        development = await get_development(connection, identifier)
        if development.verification_policy is None:
            return {}
        return {
            **development.verification_policy.model_dump(mode="json"),
            "admissions_used": await review_usage(connection, identifier),
        }
