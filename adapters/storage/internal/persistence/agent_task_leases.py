"""Claim, renew and fence workers; timeout alone never authorizes a second execution."""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import insert, select, update
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.internal.persistence.agent_task_lease_tables import (
    agent_task_leases,
)
from zeekagent.adapters.storage.internal.persistence.transactions import Database
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.serialization import utc_now


@dataclass(frozen=True)
class TaskLease:
    task_id: str
    owner: str
    token: int

    def __post_init__(self) -> None:
        if not self.task_id or not self.owner or self.token < 1:
            raise ValueError(
                "A task lease requires task identity, worker identity and a positive token."
            )


async def lease_matches(connection: AsyncConnection, lease: TaskLease) -> bool:
    return bool(
        await connection.scalar(
            select(agent_task_leases.c.task_id).where(
                agent_task_leases.c.task_id == lease.task_id,
                agent_task_leases.c.owner == lease.owner,
                agent_task_leases.c.token == lease.token,
            )
        )
    )


def fenced_worker_error() -> ServiceError:
    return ServiceError(
        ErrorCode.RUN_GENERATION_CONFLICT,
        "The background worker no longer owns this task execution.",
        409,
        details={"recovery_required": True},
    )


class TaskLeaseStore:
    def __init__(self, database: Database, owner: str, *, seconds: int = 30) -> None:
        self.database, self.owner, self.seconds = database, owner, seconds

    async def acquire(
        self,
        task_id: str,
        *,
        now: datetime | None = None,
        reconciled: bool = False,
    ) -> TaskLease | None:
        now = now or utc_now()
        async with self.database.transaction() as transaction:
            connection = transaction.connection
            row = (
                (
                    await connection.execute(
                        select(agent_task_leases).where(agent_task_leases.c.task_id == task_id)
                    )
                )
                .mappings()
                .one_or_none()
            )
            if row is not None and row["owner"] is not None:
                if datetime.fromisoformat(row["expires_at"]) > now:
                    return None
                if not reconciled:
                    raise ServiceError(
                        ErrorCode.OPERATION_RESULT_UNKNOWN,
                        "An expired worker lease requires effect reconciliation before restart.",
                        409,
                        details={"task_id": task_id},
                    )
            token = int(row["token"]) + 1 if row is not None else 1
            values = {
                "owner": self.owner,
                "token": token,
                "expires_at": (now + timedelta(seconds=self.seconds)).isoformat(),
                "updated_at": now.isoformat(),
            }
            if row is None:
                await connection.execute(
                    insert(agent_task_leases).values(task_id=task_id, **values)
                )
            else:
                await connection.execute(
                    update(agent_task_leases)
                    .where(agent_task_leases.c.task_id == task_id)
                    .values(**values)
                )
            return TaskLease(task_id, self.owner, token)

    async def valid(
        self, task_id: str, token: int, *, now: datetime | None = None, live: bool = True
    ) -> bool:
        async with self.database.engine.connect() as connection:
            return bool(
                await connection.scalar(
                    select(agent_task_leases.c.task_id).where(
                        agent_task_leases.c.task_id == task_id,
                        agent_task_leases.c.owner == self.owner,
                        agent_task_leases.c.token == token,
                        *(
                            [agent_task_leases.c.expires_at > (now or utc_now()).isoformat()]
                            if live
                            else []
                        ),
                    )
                )
            )

    async def renew(self, task_id: str, token: int) -> bool:
        now = utc_now()
        async with self.database.transaction() as transaction:
            return bool(
                await transaction.connection.scalar(
                    update(agent_task_leases)
                    .where(
                        agent_task_leases.c.task_id == task_id,
                        agent_task_leases.c.owner == self.owner,
                        agent_task_leases.c.token == token,
                        agent_task_leases.c.expires_at > now.isoformat(),
                    )
                    .values(
                        expires_at=(now + timedelta(seconds=self.seconds)).isoformat(),
                        updated_at=now.isoformat(),
                    )
                    .returning(agent_task_leases.c.task_id)
                )
            )

    async def release(self, task_id: str, token: int) -> None:
        async with self.database.transaction() as transaction:
            await transaction.connection.execute(
                update(agent_task_leases)
                .where(
                    agent_task_leases.c.task_id == task_id,
                    agent_task_leases.c.owner == self.owner,
                    agent_task_leases.c.token == token,
                )
                .values(
                    owner=None, expires_at=utc_now().isoformat(), updated_at=utc_now().isoformat()
                )
            )
