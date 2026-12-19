"""Install the coordination format on an offline copy using the runtime's table definitions."""

import json
import sqlite3
from collections.abc import Callable
from contextlib import closing
from datetime import datetime
from pathlib import Path

from pydantic import JsonValue
from sqlalchemy import Table
from sqlalchemy.dialects import sqlite
from sqlalchemy.schema import CreateColumn, CreateIndex, CreateTable

from zeekagent.adapters.storage.internal.persistence.checkpoint_payload_validation import (
    validate_payloads,
)
from zeekagent.adapters.storage.internal.persistence.checkpoint_retention import SCHEMA
from zeekagent.adapters.storage.internal.persistence.conversation_tables import (
    live_workspace_name_index,
    workspace_aliases,
    workspaces,
)
from zeekagent.adapters.storage.internal.persistence.database_schema import (
    SCHEMA_REVISION,
    framework_versions,
    require_current_database,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.context_tables import CONTEXT_TABLES
from zeekagent.adapters.storage.internal.persistence.hyperagent.handoff_tables import HANDOFF_TABLES
from zeekagent.adapters.storage.internal.persistence.hyperagent.purpose_tables import PROFILE_TABLES
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import (
    INSTALL_DISABLED,
    MODEL_SETTING,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent.tables import (
    CONVERSATION_TABLES,
    COORDINATION_TABLES,
    INITIAL_COORDINATION_TABLES,
    PLAN_TABLES,
    REPORT_TABLES,
    directory_activity_indexes,
    inputs,
    requirement_scope_index,
    run_grants,
    setting_changes,
    target_resolutions,
    work_item_workspace_page,
)
from zeekagent.adapters.storage.internal.persistence.restore_files import seal_database
from zeekagent.adapters.storage.internal.persistence.restore_guard import checked_file
from zeekagent.domain.hyper_reference_data import outcome_passages
from zeekagent.domain.serialization import utc_now
from zeekagent.domain.workspace_profile import PROFILE_CHECK_INTERVAL, RECENT_WORK_PERIOD, label_key


def revision_of(database: Path) -> str:
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        row = connection.execute("SELECT version_num FROM zeek_schema_version").fetchone()
        if row is None or not isinstance(row[0], str):
            raise ValueError("The database has no application revision.")
        return row[0]


def schedule_existing_activity(target: sqlite3.Connection) -> None:
    # Seed deadlines only. A check resolves the source again before recording any assessment.
    since = (utc_now() - RECENT_WORK_PERIOD).isoformat()
    query = """
        WITH observed(task, run, generation, stamp) AS (
            SELECT work_item_id, run_id, generation, created_at FROM zeek_hyper_workspace_reports
            WHERE kind='result' AND created_at >= ?
            UNION ALL
            SELECT json_extract(source_refs,'$.task_id'), json_extract(source_refs,'$.run_id'),
                   json_extract(source_refs,'$.generation'), first_received_at
            FROM zeek_hyper_notifications WHERE purpose='stage_result'
              AND status IN ('staged','included') AND first_received_at >= ?
        )
        SELECT ws.id, ws.location_epoch, max(observed.stamp) FROM observed
        JOIN zeek_hyper_work_items w ON w.id=observed.task AND w.management_state='managed'
        JOIN zeek_hyper_assignments a ON a.work_item_id=w.id AND a.run_id=observed.run
             AND a.generation=observed.generation AND a.status='active'
        JOIN zeek_workspaces ws ON ws.id=w.workspace_id
        JOIN zeek_hyper_target_resolutions t ON t.work_item_id=w.id
             AND t.objective_id=w.objective_id AND t.input_revision=w.input_revision
        WHERE ws.archived_at IS NULL AND ws.deleted_at IS NULL
          AND coalesce(json_extract(t.workspace,'$.location_epoch'),1)=ws.location_epoch
        GROUP BY ws.id, ws.location_epoch
    """
    target.executemany(
        "INSERT INTO zeek_workspace_profile_checks "
        "(workspace_id,location_epoch,last_activity_at,due_at) VALUES (?,?,?,?)",
        (
            (
                workspace,
                epoch,
                stamp,
                (datetime.fromisoformat(stamp) + PROFILE_CHECK_INTERVAL).isoformat(),
            )
            for workspace, epoch, stamp in target.execute(query, (since, since))
        ),
    )


def install_coordination_tables(target: sqlite3.Connection) -> None:
    from zeekagent.adapters.storage.internal.persistence.memory_tables import memory_scope_index

    pending: tuple[Table, ...]
    revision = target.execute("SELECT version_num FROM zeek_schema_version").fetchone()[0]
    # Only a staged copy may gain a checkpoint column. Existing writes retain their old
    # (task_id, idx) ordering under the empty path, just like the native SQLite saver.
    for table_name, required in SCHEMA.items():
        actual = {r[1] for r in target.execute(f"PRAGMA table_info({table_name})")}
        if table_name == "writes" and actual == required - {"task_path"}:
            target.execute("ALTER TABLE writes ADD COLUMN task_path TEXT NOT NULL DEFAULT ''")
        elif actual != required:
            raise ValueError("The source checkpoint schema is incompatible.")
    target.execute(
        "UPDATE zeek_service_meta SET value_json = ? WHERE key = 'framework_versions'",
        (json.dumps(framework_versions()),),
    )
    if revision == "current-25":
        target.execute("UPDATE zeek_schema_version SET version_num = ?", (SCHEMA_REVISION,))
        return
    if revision == "current-24":
        upgrade_conversations(target)
        target.execute("UPDATE zeek_schema_version SET version_num = ?", (SCHEMA_REVISION,))
        return
    target.execute(
        str(CreateIndex(memory_scope_index, if_not_exists=True).compile(dialect=sqlite.dialect()))
    )
    if revision in {"current-22", "current-23"}:
        pending = ()
    elif revision == "current-21":
        pending = CONTEXT_TABLES
    elif revision == "current-20":
        pending = (run_grants, *CONTEXT_TABLES)
    elif revision == "current-19":
        pending = (*PROFILE_TABLES, run_grants, *CONTEXT_TABLES)
    elif revision in {"current-16", "current-17", "current-18"}:
        pending = (workspace_aliases, *PROFILE_TABLES, run_grants, *CONTEXT_TABLES)
        if revision != "current-18":
            pending = (*REPORT_TABLES, *pending)
        if revision == "current-16":
            pending = (setting_changes, *pending)
    elif revision in {"current-12", "current-13", "current-14", "current-15"}:
        existing = {
            row[0] for row in target.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        prior: tuple[Table, ...] = INITIAL_COORDINATION_TABLES
        if revision != "current-12":
            prior = (*prior, target_resolutions)
        if revision in {"current-14", "current-15"}:
            prior = (*prior, *PLAN_TABLES)
        if revision == "current-15":
            prior = (*prior, *HANDOFF_TABLES)
        if any(table.name not in existing for table in prior):
            raise ValueError("The source coordination schema is incomplete.")
        for index in (requirement_scope_index, work_item_workspace_page):
            target.execute(
                str(CreateIndex(index, if_not_exists=True).compile(dialect=sqlite.dialect()))
            )
        pending = tuple(table for table in COORDINATION_TABLES if table not in prior)
    elif revision in {"current-10", "current-11"}:
        pending = COORDINATION_TABLES
        target.execute(INSTALL_DISABLED, (MODEL_SETTING,))
    else:
        raise ValueError("Unsupported source revision for coordination upgrade.")
    dialect = sqlite.dialect()
    for table in (
        *[table for table in pending if table not in CONVERSATION_TABLES],
        *CONVERSATION_TABLES,
    ):
        target.execute(str(CreateTable(table).compile(dialect=dialect)))
        for index in sorted(table.indexes, key=lambda value: str(value.name)):
            target.execute(str(CreateIndex(index).compile(dialect=dialect)))
    # Give each legacy objective a conversation while preserving its evidence and original IDs.
    target.execute(
        "INSERT INTO zeek_hyper_conversations "
        "(id,first_objective_id,latest_objective_id,objective_count,updated_at,title,created_at) "
        "SELECT 'hchat_' || id,id,id,1,updated_at,title,created_at FROM zeek_hyper_objectives"
    )
    target.execute(
        "INSERT INTO zeek_hyper_conversation_objectives "
        "(position,objective_id,conversation_id,creation_mode) "
        "SELECT position,id,'hchat_' || id,'automatic' FROM zeek_hyper_objectives"
    )
    if revision in {"current-20", "current-21", "current-22", "current-23"}:
        target.execute("UPDATE zeek_schema_version SET version_num = ?", (SCHEMA_REVISION,))
        return
    for table, names in (
        (
            workspaces,
            (
                "description",
                "aliases",
                "profile_modified_at",
                "purpose_revision",
                "directory_edits",
                "location_epoch",
                "display_name_key",
            ),
        ),
        (inputs, ("alias_cutoff", "profile_edit")),
    ):
        existing_columns = {r[1] for r in target.execute(f"PRAGMA table_info({table.name})")}
        for name in names:
            if name not in existing_columns:
                definition = CreateColumn(table.c[name]).compile(dialect=dialect)
                target.execute(f"ALTER TABLE {table.name} ADD COLUMN {definition}")
    for index in directory_activity_indexes:
        target.execute(str(CreateIndex(index, if_not_exists=True).compile(dialect=dialect)))
    if revision != "current-19":
        target.create_function("workspace_label_key", 1, label_key, deterministic=True)
        target.execute(
            "UPDATE zeek_workspaces SET display_name_key=workspace_label_key(display_name)"
        )
        target.execute(
            str(CreateIndex(live_workspace_name_index, if_not_exists=True).compile(dialect=dialect))
        )
        target.execute("DROP INDEX IF EXISTS ix_zeek_workspaces_live_name")
    if revision in {"current-16", "current-17", "current-18", "current-19"}:
        schedule_existing_activity(target)
        target.execute("UPDATE zeek_schema_version SET version_num = ?", (SCHEMA_REVISION,))
        return
    # Historical plans carry no confirmed source assignments. Recover only original user text.
    for objective, source, version, text in target.execute(
        "SELECT objective_id,id,input_revision,text FROM zeek_hyper_inputs WHERE issuer_kind='user'"
    ):
        target.executemany(
            "INSERT INTO zeek_hyper_source_spans "
            "(objective_id,source_input_id,source_revision,start_offset,end_offset,"
            "participant_indices,joint_required) "
            "VALUES (?,?,?,?,?,'[]',0)",
            ((objective, source, version, start, end) for start, end, _ in outcome_passages(text)),
        )
    schedule_existing_activity(target)
    target.execute("UPDATE zeek_schema_version SET version_num = ?", (SCHEMA_REVISION,))


def upgrade_conversations(target: sqlite3.Connection) -> None:
    # The old non-null first goal and positive count require rebuilding both sides of the FK.
    target.execute("CREATE TEMP TABLE old_chats AS SELECT * FROM zeek_hyper_conversations")
    target.execute(
        "CREATE TEMP TABLE old_members AS SELECT * FROM zeek_hyper_conversation_objectives"
    )
    target.execute("DROP TABLE zeek_hyper_conversation_objectives")
    target.execute("DROP TABLE zeek_hyper_conversations")
    dialect = sqlite.dialect()
    for table in CONVERSATION_TABLES:
        target.execute(str(CreateTable(table).compile(dialect=dialect)))
        for index in table.indexes:
            target.execute(str(CreateIndex(index).compile(dialect=dialect)))
    target.execute(
        "INSERT INTO zeek_hyper_conversations "
        "(id,first_objective_id,latest_objective_id,objective_count,updated_at,title,created_at) "
        "SELECT c.id,c.first_objective_id,c.latest_objective_id,c.objective_count,c.updated_at,"
        "g.title,g.created_at FROM old_chats c "
        "JOIN zeek_hyper_objectives g ON g.id=c.first_objective_id"
    )
    target.execute(
        "INSERT INTO zeek_hyper_conversation_objectives "
        "(position,objective_id,conversation_id,creation_mode) "
        "SELECT position,objective_id,conversation_id,creation_mode FROM old_members"
    )


def upgrade_staged(database: Path) -> None:
    require_current_database(database, allow_upgrade_source=True)
    with closing(sqlite3.connect(database)) as target, target:
        target.execute("PRAGMA foreign_keys=ON")
        target.execute("BEGIN IMMEDIATE")
        install_coordination_tables(target)
    seal_database(database)
    require_current_database(database, immutable=True)


def upgrade_copy(
    database: Path, stage: Path, progress: Callable[[str, int], None] | None = None
) -> dict[str, JsonValue]:
    source_revision = revision_of(database)
    target = checked_file(stage / "zeek.db", exists=False)
    if target.exists():
        raise ValueError("Upgrade requires a fresh staging directory.")
    if progress:
        progress("copy_database", 0)
    with (
        closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as source,
        closing(sqlite3.connect(target)) as destination,
    ):
        source.backup(destination, pages=4096)
    upgrade_staged(target)
    with closing(sqlite3.connect(target.as_uri() + "?mode=ro&immutable=1", uri=True)) as checked:
        verified = validate_payloads(checked, progress)
    return {
        "source_revision": source_revision,
        "target_revision": SCHEMA_REVISION,
        "verified_payloads": verified,
        "changed": True,
    }
