"""Prune inactive execution histories while retaining graph and public recovery dependencies."""

import json
from dataclasses import dataclass, field
from typing import Any

from langgraph.checkpoint.base import BaseCheckpointSaver
from pydantic import JsonValue
from sqlalchemy import delete, func, literal, select
from sqlalchemy.dialects.sqlite import insert

from zeekagent.adapters.engines.langgraph.agent.api.checkpoints import checkpoint_key
from zeekagent.adapters.engines.langgraph.agent.api.runs import GRAPH_VERSION
from zeekagent.adapters.engines.langgraph.agent.api.workflow_kernel import COMPILER_VERSION
from zeekagent.adapters.storage.api.agent_task_tables import agent_tasks
from zeekagent.adapters.storage.api.checkpoint_retention import (
    check_retention_schema,
    collect_checkpoint_payloads,
    remove_checkpoints,
)
from zeekagent.adapters.storage.api.development_repository import require_settled
from zeekagent.adapters.storage.api.development_tables import developments
from zeekagent.adapters.storage.api.operation_tables import operations, retention_pins
from zeekagent.adapters.storage.api.replay_tables import replay_previews
from zeekagent.adapters.storage.api.run_tables import config_snapshots, runs
from zeekagent.adapters.storage.api.tables import service_meta
from zeekagent.adapters.storage.api.transactions import Database
from zeekagent.domain.errors import ServiceError
from zeekagent.domain.runs import CheckpointRef, Run
from zeekagent.domain.serialization import canonical_json, content_digest, utc_now

TERMINAL = {"succeeded", "failed", "cancelled"}
Key = tuple[str, str]


@dataclass
class SavedBoundary:
    key: Key
    parents: set[Key]
    public_key: str | None
    predecessor: Key | None


@dataclass
class RetentionResult:
    removed: int = 0
    protected: int = 0
    skipped_threads: list[str] = field(default_factory=list)


class CheckpointRetention:
    def __init__(self, database: Database, saver: BaseCheckpointSaver[Any], keep: int):
        if keep < 1:
            raise ValueError("Checkpoint retention must keep at least one checkpoint.")
        self.database, self.saver, self.keep = database, saver, keep

    async def prune(self) -> RetentionResult:
        async with self.database.transaction() as transaction:
            await check_retention_schema(transaction.connection)
            await collect_checkpoint_payloads(transaction.connection)
            candidates = {
                row[0]: (row[1], row[2])
                for row in await transaction.connection.exec_driver_sql(
                    "SELECT thread_id, COUNT(*), MAX(checkpoint_id) FROM checkpoints "
                    "GROUP BY thread_id HAVING COUNT(*) > ?",
                    (self.keep,),
                )
            }
            used = select(config_snapshots.c.snapshot_json["replay_preview_id"].as_string()).where(
                config_snapshots.c.snapshot_json["replay_preview_id"].as_string().is_not(None)
            )
            expired = select(replay_previews.c.id).where(
                replay_previews.c.expires_at < utc_now().isoformat(),
                replay_previews.c.id.not_in(used),
            )
            await transaction.connection.execute(
                delete(retention_pins).where(
                    retention_pins.c.owner_kind == "replay_preview",
                    retention_pins.c.target_kind == "checkpoint",
                    retention_pins.c.owner_id.in_(expired),
                )
            )
            if not candidates:
                return RetentionResult()
            identifiers: list[JsonValue] = list(candidates)
            selected = func.json_each(canonical_json(identifiers)).table_valued("value")
            owners = [
                Run.model_validate(row)
                for row in await transaction.connection.scalars(
                    select(runs.c.snapshot_json).where(
                        runs.c.thread_id.in_(select(selected.c.value))
                    )
                )
            ]
            pin_digest = content_digest(
                sorted(
                    set(
                        await transaction.connection.scalars(
                            select(retention_pins.c.target_id).where(
                                retention_pins.c.target_kind == "checkpoint"
                            )
                        )
                    )
                )
            )
            reports = {
                key.removeprefix("checkpoint-retention:"): value
                for key, value in await transaction.connection.execute(
                    select(service_meta.c.key, service_meta.c.value_json).where(
                        service_meta.c.key.in_(
                            select(literal("checkpoint-retention:") + selected.c.value)
                        )
                    )
                )
            }
        grouped: dict[str, list[Run]] = {}
        for owner in owners:
            if owner.thread_id in candidates:
                grouped.setdefault(owner.thread_id, []).append(owner)
        result = RetentionResult()
        for thread, group in grouped.items():
            if any(
                owner.status not in TERMINAL
                or owner.graph_version not in {GRAPH_VERSION, COMPILER_VERSION}
                for owner in group
            ):
                result.skipped_threads.append(thread)
                continue
            signature = retention_signature(group, candidates[thread], pin_digest, self.keep)
            if reports.get(thread, {}).get("signature") == signature:
                continue
            await self._thread(thread, group, result)
        for thread in candidates:
            if thread.startswith("agent-task:"):
                await self._child_thread(thread, result)
        return result

    async def _child_thread(self, thread: str, result: RetentionResult) -> None:
        """Trim redundant completed child history while preserving recovery boundaries."""
        task_id = thread.removeprefix("agent-task:")
        async with self.database.engine.connect() as connection:
            task = await connection.scalar(
                select(agent_tasks.c.snapshot_json).where(agent_tasks.c.id == task_id)
            )
            if task is None:
                result.skipped_threads.append(thread)
                return
            development = await connection.scalar(
                select(developments.c.snapshot_json).where(
                    developments.c.id == task["development_id"]
                )
            )
        if development is None or development["status"] not in {"completed", "cancelled"}:
            result.skipped_threads.append(thread)
            return
        boundaries = []
        async for point in self.saver.alist({"configurable": {"thread_id": thread}}):
            config = point.config["configurable"]
            parents = point.metadata.get("parents", {})
            if (
                point.checkpoint["v"] not in {2, 4}
                or point.metadata.get("counters_since_delta_snapshot")
                or any(
                    type(value).__name__ == "_DeltaSnapshot"
                    for value in point.checkpoint["channel_values"].values()
                )
                or not isinstance(parents, dict)
                or any(not isinstance(k, str) or not isinstance(v, str) for k, v in parents.items())
            ):
                result.skipped_threads.append(thread)
                return
            namespace = config.get("checkpoint_ns", "")
            predecessor = (point.parent_config or {}).get("configurable", {}).get("checkpoint_id")
            boundaries.append(
                SavedBoundary(
                    (namespace, config["checkpoint_id"]),
                    set(parents.items()),
                    None,
                    (namespace, predecessor) if predecessor else None,
                )
            )
        if len(boundaries) <= self.keep:
            return
        async with self.database.transaction() as transaction:
            connection = transaction.connection
            current = await connection.scalar(
                select(developments.c.snapshot_json).where(
                    developments.c.id == task["development_id"]
                )
            )
            task_revision = await connection.scalar(
                select(agent_tasks.c.revision).where(agent_tasks.c.id == task_id)
            )
            header = (
                await connection.exec_driver_sql(
                    "SELECT COUNT(*), MAX(checkpoint_id) FROM checkpoints WHERE thread_id = ?",
                    (thread,),
                )
            ).one()
            if (
                current != development
                or task_revision != task["revision"]
                or tuple(header) != (len(boundaries), max(item.key[1] for item in boundaries))
            ):
                result.skipped_threads.append(thread)
                return
            try:
                await require_settled(connection, task["development_id"])
            except ServiceError:
                result.skipped_threads.append(thread)
                return
            keep = {item.key for item in boundaries[: self.keep]}
            heads: set[str] = set()
            branches: dict[Key, int] = {}
            for item in boundaries:
                if item.key[0] not in heads:
                    heads.add(item.key[0])
                    keep.add(item.key)
                if item.predecessor:
                    branches[item.predecessor] = branches.get(item.predecessor, 0) + 1
            keep.update(key for key, count in branches.items() if count > 1)
            for value in await connection.scalars(
                select(retention_pins.c.target_id).where(
                    retention_pins.c.target_kind == "agent_checkpoint"
                )
            ):
                reference = json.loads(value)
                if reference["thread_id"] == thread:
                    keep.add((reference["checkpoint_ns"], reference["checkpoint_id"]))
            indexed = {item.key: item for item in boundaries}
            queue = list(keep)
            while queue:
                key = queue.pop()
                if key not in indexed:
                    result.skipped_threads.append(thread)
                    return
                for parent in indexed[key].parents:
                    if parent not in keep:
                        keep.add(parent)
                        queue.append(parent)
            removed = set(indexed) - keep
            await remove_checkpoints(connection, thread, removed)
            report = {
                "removed": len(removed),
                "retained": len(keep),
                "target": self.keep,
                "reasons": {key[1]: ["retention:development_recovery"] for key in keep},
            }
            statement = insert(service_meta).values(
                key="checkpoint-retention:" + thread, value_json=report
            )
            await connection.execute(
                statement.on_conflict_do_update(
                    index_elements=[service_meta.c.key],
                    set_={"value_json": report, "version": service_meta.c.version + 1},
                )
            )
            result.removed += len(removed)
            result.protected += len(keep - {item.key for item in boundaries[: self.keep]})

    async def _thread(self, thread: str, owners: list[Run], result: RetentionResult) -> None:
        by_id = {owner.id: owner for owner in owners}
        boundaries: list[SavedBoundary] = []
        unsafe = False
        async for saved in self.saver.alist({"configurable": {"thread_id": thread}}):
            identity = saved.config["configurable"]
            namespace, identifier = identity.get("checkpoint_ns", ""), identity["checkpoint_id"]
            values = saved.checkpoint["channel_values"]
            if (
                saved.checkpoint["v"] not in {2, 4}
                or saved.metadata.get("counters_since_delta_snapshot")
                or any(type(value).__name__ == "_DeltaSnapshot" for value in values.values())
            ):
                unsafe = True
            parent_map = saved.metadata.get("parents", {})
            if not isinstance(parent_map, dict) or any(
                not isinstance(key, str) or not isinstance(value, str)
                for key, value in parent_map.items()
            ):
                unsafe = True
                parent_map = {}
            public_key = None
            if not namespace:
                owner_id = values.get("run_id")
                owner = by_id.get(owner_id) if isinstance(owner_id, str) else None
                if owner is not None and values.get("config_digest") == owner.config_digest:
                    public_key = checkpoint_key(
                        CheckpointRef(
                            thread_id=thread,
                            checkpoint_ns="",
                            checkpoint_id=identifier,
                            graph_version=owner.graph_version,
                            config_digest=owner.config_digest,
                        )
                    )
                elif saved.metadata.get("step", -1) >= 0:
                    unsafe = True
            previous = (saved.parent_config or {}).get("configurable", {})
            predecessor = (
                (namespace, previous["checkpoint_id"]) if previous.get("checkpoint_id") else None
            )
            boundaries.append(
                SavedBoundary(
                    (namespace, identifier), set(parent_map.items()), public_key, predecessor
                )
            )
        if unsafe:
            result.skipped_threads.append(thread)
            return
        if len(boundaries) <= self.keep:
            return
        async with self.database.transaction() as transaction:
            current = [
                Run.model_validate(value)
                for value in await transaction.connection.scalars(
                    select(runs.c.snapshot_json).where(runs.c.thread_id == thread)
                )
            ]
            if {owner.id: owner.version for owner in current} != {
                owner.id: owner.version for owner in owners
            } or any(owner.status not in TERMINAL for owner in current):
                result.skipped_threads.append(thread)
                return
            unsettled = await transaction.connection.scalar(
                select(operations.c.id)
                .where(
                    operations.c.run_id.in_(by_id), operations.c.status.in_(["running", "unknown"])
                )
                .limit(1)
            )
            if unsettled is not None:
                result.skipped_threads.append(thread)
                return
            pins = set(
                await transaction.connection.scalars(
                    select(retention_pins.c.target_id).where(
                        retention_pins.c.target_kind == "checkpoint"
                    )
                )
            )
            keep = {item.key for item in boundaries[: self.keep]}
            latest: dict[str, Key] = {}
            reasons: dict[str, list[str]] = {}
            for item in boundaries:
                if item.key[0] not in latest:
                    latest[item.key[0]] = item.key
                    keep.add(item.key)
                    reasons.setdefault(item.key[1], []).append("retention:namespace_head")
                if item.public_key in pins:
                    keep.add(item.key)
            for owner in current:
                if owner.checkpoint_ref is not None:
                    keep.add(
                        (owner.checkpoint_ref.checkpoint_ns, owner.checkpoint_ref.checkpoint_id)
                    )
                    reasons.setdefault(owner.checkpoint_ref.checkpoint_id, []).append(owner.id)
            by_key = {item.key: item for item in boundaries}
            children: dict[Key, set[Key]] = {}
            for item in boundaries:
                if item.predecessor is not None:
                    children.setdefault(item.predecessor, set()).add(item.key)
            for predecessor, descendants in children.items():
                if len(descendants) > 1 and predecessor in by_key:
                    keep.add(predecessor)
                    reasons.setdefault(predecessor[1], []).append("retention:branch_point")
            queue = list(keep)
            while queue:
                key = queue.pop()
                boundary = by_key.get(key)
                if boundary is None:
                    continue
                for parent in boundary.parents:
                    if parent not in by_key:
                        result.skipped_threads.append(thread)
                        return
                    if parent in by_key and parent not in keep:
                        keep.add(parent)
                        reasons.setdefault(parent[1], []).append("retention:subgraph_parent")
                        queue.append(parent)
            removed = set(by_key) - keep
            await remove_checkpoints(transaction.connection, thread, removed)
            report = {
                "removed": len(removed),
                "retained": len(set(by_key) & keep),
                "target": self.keep,
                "reasons": reasons,
                "signature": retention_signature(
                    current,
                    (len(by_key) - len(removed), boundaries[0].key[1]),
                    content_digest(sorted(pins)),
                    self.keep,
                ),
            }
            statement = insert(service_meta).values(
                key="checkpoint-retention:" + thread, value_json=report
            )
            await transaction.connection.execute(
                statement.on_conflict_do_update(
                    index_elements=[service_meta.c.key],
                    set_={"value_json": report, "version": service_meta.c.version + 1},
                )
            )
            result.removed += len(removed)
            result.protected += len(
                (set(by_key) & keep) - {item.key for item in boundaries[: self.keep]}
            )


def retention_signature(owners: list[Run], header: tuple[int, str], pins: str, keep: int) -> str:
    return content_digest(
        {
            "runs": {owner.id: owner.version for owner in owners},
            "header": list(header),
            "pins": pins,
            "keep": keep,
            "format": 1,
        }
    )
