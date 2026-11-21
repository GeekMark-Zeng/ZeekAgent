"""Install the coordination format on an offline copy using the runtime's table definitions."""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from pydantic import JsonValue
from sqlalchemy import Table
from sqlalchemy.dialects import sqlite
from sqlalchemy.schema import CreateIndex, CreateTable

from zeekagent.modules.storage.internal.persistence.checkpoint_payload_validation import (
    validate_payloads,
)
from zeekagent.modules.storage.internal.persistence.database_schema import (
    SCHEMA_REVISION,
    require_current_database,
)
from zeekagent.modules.storage.internal.persistence.hyperagent.tables import (
    COORDINATION_TABLES,
    INITIAL_COORDINATION_TABLES,
    PLAN_TABLES,
    requirement_scope_index,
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
    if revision in {"current-12", "current-13", "current-14"}:
        existing = {
            row[0] for row in target.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        prior: tuple[Table, ...] = INITIAL_COORDINATION_TABLES
        if revision != "current-12":
            prior = (*prior, target_resolutions)
        if revision == "current-14":
            prior = (*prior, *PLAN_TABLES)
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
