"""Read-only access to completed evidence from compatible segments of one goal."""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncConnection

from zeekagent.adapters.storage.api.conversation_tables import sessions
from zeekagent.adapters.storage.api.run_tables import config_snapshots, runs
from zeekagent.domain.operations import ExecutionContext


async def prior_evidence_runs(
    connection: AsyncConnection, run_id: str, context: ExecutionContext | None = None
) -> dict[str, dict[str, Any]]:
    current = (
        await connection.execute(
            select(runs.c.session_id, config_snapshots.c.snapshot_json, sessions.c.working_copy_id)
            .join(config_snapshots, runs.c.config_snapshot_id == config_snapshots.c.id)
            .join(sessions, sessions.c.id == runs.c.session_id)
            .where(runs.c.id == run_id)
        )
    ).first()
    if current is None:
        return {}
    session_id, configuration, copy_id = current
    development_id = configuration.get("development_id")
    if not development_id:
        return {}
    if context is not None and (
        context.mode != configuration["execution_mode"]
        or context.working_copy_id != copy_id
        or context.environment_id is not None
        or context.trusted_host_mcp
    ):
        return {}
    values = await connection.execute(
        select(
            runs.c.id,
            runs.c.snapshot_json["generation"].as_integer().label("generation"),
            runs.c.snapshot_json["config_digest"].as_string().label("config_digest"),
        )
        .join(config_snapshots, runs.c.config_snapshot_id == config_snapshots.c.id)
        .where(
            runs.c.id != run_id,
            runs.c.session_id == session_id,
            runs.c.status.in_(["succeeded", "failed", "cancelled"]),
            config_snapshots.c.snapshot_json["development_id"].as_string() == development_id,
            config_snapshots.c.snapshot_json["workspace_id"].as_string()
            == configuration.get("workspace_id"),
            config_snapshots.c.snapshot_json["execution_mode"].as_string()
            == configuration["execution_mode"],
            config_snapshots.c.snapshot_json["context_epoch"].as_integer()
            == configuration["context_epoch"],
        )
    )
    return {
        row["id"]: {**dict(row), "workspace_id": configuration.get("workspace_id")}
        for row in values.mappings()
    }
