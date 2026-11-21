"""Install the coordination format on an offline copy using the runtime's table definitions."""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from pydantic import JsonValue
from sqlalchemy import Table
from sqlalchemy.dialects import sqlite
from sqlalchemy.schema import CreateColumn, CreateIndex, CreateTable

from zeekagent.domain.hyper_source_text import source_passages
from zeekagent.domain.workspace_profile import label_key
from zeekagent.modules.storage.internal.persistence.checkpoint_payload_validation import (
    validate_payloads,
)
from zeekagent.modules.storage.internal.persistence.conversation_tables import (
    live_workspace_name_index,
    workspace_aliases,
    workspaces,
)
from zeekagent.modules.storage.internal.persistence.database_schema import (
    SCHEMA_REVISION,
    require_current_database,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.handoff_tables import HANDOFF_TABLES
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    COORDINATION_TABLES,
    INITIAL_COORDINATION_TABLES,
    PLAN_TABLES,
    REPORT_TABLES,
    inputs,
    requirement_scope_index,
    setting_changes,
    target_resolutions,
    work_item_workspace_page,
)
from zeekagent.modules.storage.internal.persistence.restore_files import seal_database
from zeekagent.modules.storage.internal.persistence.restore_guard import checked_file


def revision_of(database: Path) -> str:
    with closing(sqlite3.connect(database.as_uri() + "?mode=ro", uri=True)) as connection:
        row = connection.execute("SELECT version_num FROM zeek_schema_version").fetchone()
        if row is None or not isinstance(row[0], str):
            raise ValueError("The database has no application revision.")
        return row[0]


def install_coordination_tables(target: sqlite3.Connection) -> None:
    pending: tuple[Table, ...]
    revision = target.execute("SELECT version_num FROM zeek_schema_version").fetchone()[0]
    if revision in {"current-16", "current-17", "current-18"}:
        pending = (workspace_aliases,)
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
    else:
        raise ValueError("Unsupported source revision for coordination upgrade.")
    dialect = sqlite.dialect()
    for table in pending:
        target.execute(str(CreateTable(table).compile(dialect=dialect)))
        for index in sorted(table.indexes, key=lambda value: str(value.name)):
            target.execute(str(CreateIndex(index).compile(dialect=dialect)))
    for table, names in (
        (
            workspaces,
            (
                "description",
                "aliases",
                "profile_modified_at",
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
    target.create_function("workspace_label_key", 1, label_key, deterministic=True)
    target.execute("UPDATE zeek_workspaces SET display_name_key=workspace_label_key(display_name)")
    target.execute(
        str(CreateIndex(live_workspace_name_index, if_not_exists=True).compile(dialect=dialect))
    )
    target.execute("DROP INDEX IF EXISTS ix_zeek_workspaces_live_name")
    if revision in {"current-16", "current-17", "current-18"}:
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
            ((objective, source, version, start, end) for start, end, _ in source_passages(text)),
        )
    target.execute("UPDATE zeek_schema_version SET version_num = ?", (SCHEMA_REVISION,))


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
