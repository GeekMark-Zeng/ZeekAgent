"""Read retained checkpoints through the public saver API, outside writer transactions."""

from datetime import UTC, datetime
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import BaseCheckpointSaver, CheckpointTuple
from pydantic import JsonValue
from sqlalchemy import and_, select

from zeekagent.domain.checkpoints import Checkpoint, CheckpointPage
from zeekagent.domain.errors import ErrorCode, ServiceError
from zeekagent.domain.runs import CheckpointRef, Run
from zeekagent.modules.agent.api.runs import GRAPH_VERSION
from zeekagent.modules.agent.internal.application.checkpoint_progress import (
    saved_progress,
    task_excerpt,
)
from zeekagent.modules.agent.internal.runtime.workflow_kernel import COMPILER_VERSION
from zeekagent.modules.execution.api.resources import ResourceService
from zeekagent.modules.storage.api.conversation_tables import turns
from zeekagent.modules.storage.api.operation_tables import retention_pins
from zeekagent.modules.storage.api.pagination import Paginator
from zeekagent.modules.storage.api.run_tables import runs
from zeekagent.modules.storage.api.tables import service_meta
from zeekagent.modules.storage.api.transactions import Database, Transaction


def checkpoint_config(reference: CheckpointRef) -> RunnableConfig:
    return {
        "configurable": {
            "thread_id": reference.thread_id,
            "checkpoint_ns": reference.checkpoint_ns,
            "checkpoint_id": reference.checkpoint_id,
        }
    }


def checkpoint_key(reference: CheckpointRef) -> str:
    from zeekagent.domain.serialization import content_digest

    return content_digest(reference.model_dump(mode="json"))


def checkpoint_metadata(saved: CheckpointTuple, owner: Run) -> Checkpoint | None:
    values = saved.checkpoint["channel_values"]
    config = saved.config.get("configurable", {})
    step, generation = saved.metadata.get("step"), values.get("generation")
    if (
        config.get("thread_id") != owner.thread_id
        or config.get("checkpoint_ns", "") != ""
        or not config.get("checkpoint_id")
        or values.get("run_id") != owner.id
        or not isinstance(step, int)
        or step < 0
        or not isinstance(generation, int)
        or generation < 1
    ):
        return None
    digest = values.get("config_digest")
    compatible = digest == owner.config_digest and owner.graph_version in {
        GRAPH_VERSION,
        COMPILER_VERSION,
    }
    return Checkpoint(
        checkpoint_ref=CheckpointRef(
            thread_id=owner.thread_id,
            checkpoint_ns="",
            checkpoint_id=config["checkpoint_id"],
            graph_version=owner.graph_version,
            config_digest=str(digest or ""),
        ),
        source_run_id=owner.id,
        generation=generation,
        superstep=step,
        recoverable=compatible,
        reason=None if compatible else "The saved graph or configuration is incompatible.",
        **saved_progress(saved, workflow=owner.workflow_version_id is not None),
    )


class CheckpointService:
    def __init__(self, database: Database, saver: BaseCheckpointSaver[Any]) -> None:
        self.database, self.saver = database, saver

    async def owned(self, run: Run, reference: CheckpointRef) -> CheckpointTuple:
        if (
            reference.thread_id != run.thread_id
            or reference.checkpoint_ns != ""
            or reference.graph_version != run.graph_version
            or reference.config_digest != run.config_digest
        ):
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Checkpoint reference does not belong to this run.",
                409,
            )
        saved = await self.saver.aget_tuple(checkpoint_config(reference))
        if saved is None:
            raise ServiceError(
                ErrorCode.CHECKPOINT_EXPIRED, "The checkpoint is no longer retained.", 410
            )
        metadata = checkpoint_metadata(saved, run)
        if metadata is None or not metadata.recoverable:
            raise ServiceError(
                ErrorCode.DEPENDENCY_CONFLICT,
                "Checkpoint state is incompatible with this run.",
                409,
            )
        return saved

    async def page(
        self,
        session_id: str,
        *,
        limit: int = 50,
        cursor: str | None = None,
        snapshot_cursor: str | None = None,
    ) -> CheckpointPage:
        await ResourceService(self.database).get_session(session_id)
        items: list[Checkpoint] = []
        if cursor is None and snapshot_cursor is None:
            async with self.database.engine.connect() as connection:
                owners = {}
                tasks = {}
                for value, ordinal, user_input in await connection.execute(
                    select(runs.c.snapshot_json, turns.c.ordinal, turns.c.input_json)
                    .outerjoin(
                        turns,
                        and_(turns.c.id == runs.c.turn_id, turns.c.session_id == runs.c.session_id),
                    )
                    .where(runs.c.session_id == session_id)
                ):
                    owners[value["id"]] = Run.model_validate(value)
                    tasks[value["id"]] = (ordinal, task_excerpt(user_input))
                pins: dict[str, list[str]] = {}
                reports = {
                    key.removeprefix("checkpoint-retention:"): value.get("reasons", {})
                    for key, value in await connection.execute(
                        select(service_meta.c.key, service_meta.c.value_json).where(
                            service_meta.c.key.in_(
                                [
                                    "checkpoint-retention:" + owner.thread_id
                                    for owner in owners.values()
                                ]
                            )
                        )
                    )
                    if isinstance(value, dict)
                }
                for target, identifier in await connection.execute(
                    select(retention_pins.c.target_id, retention_pins.c.owner_id).where(
                        retention_pins.c.target_kind == "checkpoint"
                    )
                ):
                    pins.setdefault(target, []).append(identifier)
            for thread in sorted({owner.thread_id for owner in owners.values()}):
                async for saved in self.saver.alist(
                    {"configurable": {"thread_id": thread, "checkpoint_ns": ""}}
                ):
                    owner = owners.get(saved.checkpoint["channel_values"].get("run_id"))
                    if owner is None:
                        continue
                    item = checkpoint_metadata(saved, owner)
                    if item is not None:
                        item.turn_number, item.task_excerpt = tasks[owner.id]
                        item.protected_by = sorted(
                            set(pins.get(checkpoint_key(item.checkpoint_ref), []))
                            | set(
                                reports.get(thread, {}).get(item.checkpoint_ref.checkpoint_id, [])
                            )
                        )
                        if item.checkpoint_ref == owner.checkpoint_ref and owner.status not in {
                            "succeeded",
                            "failed",
                            "cancelled",
                        }:
                            item.protected_by = sorted(set([*item.protected_by, owner.id]))
                        items.append(item)
                        if len(items) > 10000:
                            raise ServiceError(
                                ErrorCode.PAYLOAD_TOO_LARGE,
                                "The checkpoint catalog exceeds its snapshot limit.",
                                413,
                            )
            earliest = datetime.min.replace(tzinfo=UTC)
            items.sort(
                key=lambda item: (item.saved_at or earliest, item.checkpoint_ref.checkpoint_id),
                reverse=True,
            )

        async def read(transaction: Transaction) -> list[dict[str, JsonValue]]:
            return [item.model_dump(mode="json") for item in items]

        result = await Paginator(self.database).page(
            {"resource": "checkpoints", "session_id": session_id},
            read,
            limit=limit,
            cursor=cursor,
            snapshot_cursor=snapshot_cursor,
        )
        return CheckpointPage.model_validate(result.model_dump())
