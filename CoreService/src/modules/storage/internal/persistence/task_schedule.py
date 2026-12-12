"""Small, revision-checked scheduling facts, never an authority for admission."""

from dataclasses import dataclass
from itertools import batched

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncConnection
from sqlalchemy.sql import ColumnElement

from zeekagent.domain.agent_tasks import TaskStatus
from zeekagent.modules.storage.internal.persistence.agent_task_tables import (
    agent_task_events,
    agent_tasks,
)


@dataclass(frozen=True, slots=True)
class TaskHeader:
    id: str
    revision: int
    status: TaskStatus
    dependencies: tuple[str, ...]
    position: int


class TaskSchedule:
    """Keep only the latest header per task. Never cache file contents, results or grants."""

    def __init__(self) -> None:
        self._headers: dict[str, TaskHeader] = {}
        self._ordered: tuple[TaskHeader, ...] = ()

    async def read(
        self, connection: AsyncConnection, development_id: str, scope: list[ColumnElement[bool]]
    ) -> tuple[TaskHeader, ...]:
        t, e = agent_tasks.c, agent_task_events.c
        revisions = await connection.execute(select(t.id, t.revision).where(*scope))
        prior = self._headers
        current = {}
        changed = []
        for identifier, revision in revisions:
            item = prior.get(identifier)
            if item is not None and item.revision == revision:
                current[identifier] = item
            else:
                changed.append(identifier)
        if not changed and len(current) == len(prior):
            return self._ordered

        # Creation order comes from the journal, not the clock or a random identifier.
        for batch in batched(changed, 512):
            positions = (
                select(e.task_id, func.min(e.sequence).label("position"))
                .where(e.development_id == development_id, e.task_id.in_(batch))
                .group_by(e.task_id)
                .subquery()
            )
            rows = await connection.execute(
                select(
                    t.id,
                    t.revision,
                    t.snapshot_json["status"].as_string(),
                    t.snapshot_json["contract"]["depends_on"],
                    positions.c.position,
                )
                .outerjoin(positions, positions.c.task_id == t.id)
                .where(*scope, t.id.in_(batch))
            )
            for identifier, revision, status, dependencies, position in rows:
                current[identifier] = TaskHeader(
                    identifier, revision, status, tuple(dependencies or ()), position or 0
                )
        ordered = tuple(sorted(current.values(), key=lambda item: (item.position, item.id)))
        self._headers = current
        self._ordered = ordered
        return ordered
