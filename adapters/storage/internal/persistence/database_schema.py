"""Create the current database layout; existing formats are never upgraded implicitly."""

import json
import sqlite3
from contextlib import closing
from importlib.metadata import version
from pathlib import Path
from typing import Literal

from sqlalchemy import Column, String, Table, insert
from sqlalchemy.ext.asyncio import AsyncEngine
from sqlalchemy.schema import CreateIndex

from zeekagent.adapters.storage.internal.persistence import (
    agent_task_lease_tables as agent_task_lease_tables,
)
from zeekagent.adapters.storage.internal.persistence import (
    agent_task_mailbox_tables as agent_task_mailbox_tables,
)
from zeekagent.adapters.storage.internal.persistence import agent_task_tables as agent_task_tables
from zeekagent.adapters.storage.internal.persistence import approval_tables as approval_tables
from zeekagent.adapters.storage.internal.persistence import artifact_tables as artifact_tables
from zeekagent.adapters.storage.internal.persistence import change_tables as change_tables
from zeekagent.adapters.storage.internal.persistence import compression_tables as compression_tables
from zeekagent.adapters.storage.internal.persistence import (
    configuration_tables as configuration_tables,
)
from zeekagent.adapters.storage.internal.persistence import context_tables as context_tables
from zeekagent.adapters.storage.internal.persistence import (
    continuation_tables as continuation_tables,
)
from zeekagent.adapters.storage.internal.persistence import (
    conversation_tables as conversation_tables,
)
from zeekagent.adapters.storage.internal.persistence import credential_tables as credential_tables
from zeekagent.adapters.storage.internal.persistence import debug_tables as debug_tables
from zeekagent.adapters.storage.internal.persistence import development_tables as development_tables
from zeekagent.adapters.storage.internal.persistence import discovery_tables as discovery_tables
from zeekagent.adapters.storage.internal.persistence import execution_tables as execution_tables
from zeekagent.adapters.storage.internal.persistence import (
    file_ownership_tables as file_ownership_tables,
)
from zeekagent.adapters.storage.internal.persistence import fork_tables as fork_tables
from zeekagent.adapters.storage.internal.persistence import (
    installation_tables as installation_tables,
)
from zeekagent.adapters.storage.internal.persistence import job_tables as job_tables
from zeekagent.adapters.storage.internal.persistence import mcp_tables as mcp_tables
from zeekagent.adapters.storage.internal.persistence import memory_tables as memory_tables
from zeekagent.adapters.storage.internal.persistence import oauth_tables as oauth_tables
from zeekagent.adapters.storage.internal.persistence import operation_tables as operation_tables
from zeekagent.adapters.storage.internal.persistence import process_tables as process_tables
from zeekagent.adapters.storage.internal.persistence import provider_tables as provider_tables
from zeekagent.adapters.storage.internal.persistence import replay_tables as replay_tables
from zeekagent.adapters.storage.internal.persistence import resource_tables as resource_tables
from zeekagent.adapters.storage.internal.persistence import run_tables as run_tables
from zeekagent.adapters.storage.internal.persistence import settings_tables as settings_tables
from zeekagent.adapters.storage.internal.persistence import share_tables as share_tables
from zeekagent.adapters.storage.internal.persistence import summary_tables as summary_tables
from zeekagent.adapters.storage.internal.persistence import workflow_tables as workflow_tables
from zeekagent.adapters.storage.internal.persistence import (
    working_copy_tables as working_copy_tables,
)
from zeekagent.adapters.storage.internal.persistence.cleanup_indexes import CLEANUP_INDEXES
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import (
    grant_readers,
    source_dependents,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.queue_counts import (
    install_item_totals,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import (
    INSTALL_DISABLED,
    MODEL_SETTING,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    COORDINATION_TABLES,
    assignment_history,
    bound_objectives,
    dispatch_group_index,
    dispatch_turn_indexes,
    execution_scope_index,
    goal_progress_date,
    input_recipients,
    input_strategy_history,
    notification_indexes,
    objective_state_page,
    pending_producers_index,
    pending_workspace_choices,
    source_progress,
    source_work,
    superseded_handoffs,
    workspace_state_page,
)
from zeekagent.adapters.storage.internal.persistence.memory_tables import memory_scope_index
from zeekagent.adapters.storage.internal.persistence.tables import metadata

SCHEMA_REVISION = "current-26"
PREVIOUS_FRAMEWORK = {
    "langgraph": "1.2.14",
    "langgraph-checkpoint": "4.2.0",
    "langgraph-checkpoint-sqlite": "3.1.1",
}
UPGRADE_SOURCES = frozenset(
    {
        "current-11",
        "current-12",
        "current-13",
        "current-14",
        "current-15",
        "current-16",
        "current-17",
        "current-18",
        "current-19",
        "current-20",
        "current-21",
        "current-22",
        "current-23",
        "current-24",
        "current-25",
    }
)
schema_version = Table(
    "zeek_schema_version",
    metadata,
    Column("version_num", String, primary_key=True),
)


class DatabaseFormatError(RuntimeError):
    """The existing database cannot be opened by this service runtime."""

    def __init__(
        self, message: str, *, maintenance_action: Literal["upgrade", "compact"] | None = None
    ):
        super().__init__(message)
        self.maintenance_action = maintenance_action


def framework_versions() -> dict[str, str]:
    return {
        package: version(package)
        for package in ("langgraph", "langgraph-checkpoint", "langgraph-checkpoint-sqlite")
    }


def require_current_database(
    database: Path,
    *,
    immutable: bool = False,
    allow_compaction_source: bool = False,
    allow_upgrade_source: bool = False,
) -> None:
    if not database.exists() or database.stat().st_size == 0:
        return
    query = "?mode=ro&immutable=1" if immutable else "?mode=ro"
    with closing(sqlite3.connect(database.as_uri() + query, uri=True)) as connection:
        tables = {
            row[0]
            for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if not tables:
            return
        revision = (
            connection.execute("SELECT version_num FROM zeek_schema_version").fetchone()
            if "zeek_schema_version" in tables
            else None
        )
        accepted = {(SCHEMA_REVISION,)}
        if allow_upgrade_source or allow_compaction_source:
            accepted.update((source,) for source in UPGRADE_SOURCES)
        if allow_compaction_source:
            accepted.add(("current-10",))
        if revision and revision[0] in UPGRADE_SOURCES | {SCHEMA_REVISION, "current-10"}:
            if "zeek_service_meta" not in tables:
                raise DatabaseFormatError(
                    "The database metadata is incomplete. Restore a verified copy."
                )
            stored = connection.execute(
                "SELECT value_json FROM zeek_service_meta WHERE key = ?", ("framework_versions",)
            ).fetchone()
            saved = json.loads(stored[0]) if stored is not None else None
            legacy = revision[0] != SCHEMA_REVISION and saved == PREVIOUS_FRAMEWORK
            if stored is not None and not legacy and saved != framework_versions():
                raise DatabaseFormatError(
                    "The saved framework state does not match the installed runtime. "
                    "Use a compatible runtime or a verified compatible backup."
                )
        if revision not in accepted:
            if revision and revision[0] in UPGRADE_SOURCES:
                raise DatabaseFormatError(
                    "Stop the service and run 'database upgrade' on this data directory "
                    "to migrate the database and preserve the original.",
                    maintenance_action="upgrade",
                )
            if revision != ("current-10",):
                raise DatabaseFormatError(
                    "This service requires a fresh data directory or its current database format. "
                    "The existing database was left unchanged. Select a compatible data directory."
                )
            raise DatabaseFormatError(
                "The database format does not match this service. Stop the service and use "
                "'database compact' to migrate current-10 losslessly, or select a compatible "
                "data directory. The existing database was left unchanged.",
                maintenance_action="compact",
            )
        if revision == (SCHEMA_REVISION,) and any(
            table.name not in tables for table in COORDINATION_TABLES
        ):
            raise DatabaseFormatError(
                "The coordination schema is incomplete. Restore a verified database copy."
            )
        if revision == (SCHEMA_REVISION,):
            if "task_path" not in {r[1] for r in connection.execute("PRAGMA table_info(writes)")}:
                raise DatabaseFormatError(
                    "Checkpoint write metadata is incomplete. Restore a verified copy."
                )
            for table, required in (
                (
                    "zeek_workspaces",
                    {
                        "description",
                        "display_name_key",
                        "aliases",
                        "profile_modified_at",
                        "purpose_revision",
                        "directory_edits",
                        "location_epoch",
                    },
                ),
                ("zeek_hyper_inputs", {"alias_cutoff", "profile_edit"}),
            ):
                if not required.issubset(
                    r[1] for r in connection.execute(f"PRAGMA table_info({table})")
                ):
                    raise DatabaseFormatError(
                        "The workspace directory schema is incomplete. Restore a verified copy."
                    )


async def initialize_schema(engine: AsyncEngine) -> None:
    async with engine.begin() as connection:
        tables = await connection.exec_driver_sql(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='zeek_schema_version'"
        )
        if tables.first() is not None:
            # Optional indexes preserve the current format, data and foreign-key enforcement.
            # Existing databases get them once; subsequent starts only inspect index metadata.
            for index in (
                execution_scope_index,
                bound_objectives,
                dispatch_group_index,
                *dispatch_turn_indexes,
                pending_producers_index,
                objective_state_page,
                workspace_state_page,
                input_recipients,
                input_strategy_history,
                memory_scope_index,
                *notification_indexes,
                goal_progress_date,
                pending_workspace_choices,
                approval_tables.pending_run_reviews,
                run_tables.pending_run_questions,
                *CLEANUP_INDEXES,
                artifact_tables.snapshot_lookup_index,
                operation_tables.browser_evidence_by_operation,
                operation_tables.unknown_run_operations,
                operation_tables.running_run_operations,
                process_tables.live_run_processes,
                job_tables.queued_jobs_index,
                job_tables.job_state_kind_index,
                job_tables.plan_summary_index,
                continuation_tables.queued_continuations_index,
                conversation_tables.live_workspace_sessions_index,
                conversation_tables.live_workspace_name_index,
                conversation_tables.live_workspace_path_index,
                run_tables.queued_session_runs_index,
                assignment_history,
                grant_readers,
                source_dependents,
                source_work,
                superseded_handoffs,
                source_progress,
            ):
                await connection.execute(CreateIndex(index, if_not_exists=True))
            await install_item_totals(connection)
            return
        await connection.run_sync(metadata.create_all)
        await connection.exec_driver_sql(
            "CREATE VIRTUAL TABLE zeek_message_search USING fts5("
            "tokens, content='', "
            "tokenize='unicode61 remove_diacritics 2')"
        )
        await connection.exec_driver_sql(
            "CREATE VIRTUAL TABLE zeek_memory_search USING fts5("
            "memory_id UNINDEXED, tokens, tokenize='unicode61 remove_diacritics 2')"
        )
        await connection.execute(insert(schema_version).values(version_num=SCHEMA_REVISION))
        await connection.exec_driver_sql(INSTALL_DISABLED, (MODEL_SETTING,))
        await install_item_totals(connection)
