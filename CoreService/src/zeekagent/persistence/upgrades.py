"""Back up SQLite consistently before application or framework upgrades."""

import asyncio
import hashlib
import json
import re
import shutil
import sqlite3
from contextlib import closing
from importlib.metadata import version
from importlib.resources import files
from pathlib import Path

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, inspect
from sqlalchemy.ext.asyncio import AsyncEngine

from zeekagent.domain.serialization import new_id, utc_now


def framework_versions() -> dict[str, str]:
    return {
        package: version(package)
        for package in ("langgraph", "langgraph-checkpoint", "langgraph-checkpoint-sqlite")
    }


def migration_config() -> Config:
    config = Config()
    config.set_main_option("script_location", str(files("zeekagent.persistence.migrations")))
    return config


def needs_upgrade(connection: Connection) -> tuple[bool, bool, str | None]:
    script = ScriptDirectory.from_config(migration_config())
    current = MigrationContext.configure(
        connection, opts={"version_table": "zeek_schema_version"}
    ).get_current_revision()
    if current is not None and current not in {item.revision for item in script.walk_revisions()}:
        raise RuntimeError("The database schema is newer than or incompatible with this service.")
    tables = inspect(connection).get_table_names()
    stored_versions = None
    if "zeek_service_meta" in tables:
        stored = connection.exec_driver_sql(
            "SELECT value_json FROM zeek_service_meta WHERE key = ?", ("framework_versions",)
        ).scalar_one_or_none()
        if stored is not None:
            stored_versions = json.loads(stored)
    required = current != script.get_current_head() or stored_versions != framework_versions()
    return required, bool(tables), current


def _backup(database: Path, schema: str | None) -> Path:
    destination = database.parent / "backups" / new_id("backup")
    if not destination.resolve().is_relative_to(database.parent.resolve()):
        raise ValueError("The backup directory must stay within the service data directory.")
    destination.mkdir(parents=True)
    backup_database = destination / "zeek.db"
    try:
        with (
            closing(sqlite3.connect(database)) as source,
            closing(sqlite3.connect(backup_database)) as target,
        ):
            source.backup(target)
        with backup_database.open("rb") as data:
            digest = hashlib.file_digest(data, "sha256").hexdigest()
        (destination / "manifest.json").write_text(
            json.dumps(
                {
                    "schema_version": "zeek.backup/1",
                    "created_at": utc_now().isoformat(),
                    "application_revision": schema,
                    "database_sha256": digest,
                    "data_directory": str(database.parent.resolve()),
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    except BaseException:
        shutil.rmtree(destination)
        raise
    return destination


async def create_backup(database: Path, schema: str | None) -> Path:
    return await asyncio.to_thread(_backup, database, schema)


def _migrate(connection: Connection) -> None:
    config = migration_config()
    config.attributes["connection"] = connection
    command.upgrade(config, "head")


async def migrate(engine: AsyncEngine, database: Path) -> None:
    async with engine.connect() as connection:
        required, existing, current = await connection.run_sync(needs_upgrade)
    if not required:
        return
    if existing:
        await create_backup(database, current)
    async with engine.connect() as connection:
        # SQLite table rebuilds require disabling FK enforcement outside the transaction.
        # Validate the complete graph before committing, then restore enforcement.
        await connection.exec_driver_sql("PRAGMA foreign_keys=OFF")
        await connection.commit()
        try:
            await connection.exec_driver_sql("BEGIN IMMEDIATE")
            await connection.run_sync(_migrate)
            violations = (await connection.exec_driver_sql("PRAGMA foreign_key_check")).all()
            if violations:
                raise RuntimeError("The upgraded database contains invalid foreign keys.")
            await connection.commit()
        finally:
            if connection.in_transaction():
                await connection.rollback()
            await connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            await connection.commit()


def prune_upgrade_backups(database: Path, retain: int) -> None:
    directory = database.parent / "backups"
    if not directory.is_dir():
        return
    if directory.resolve() != database.parent.resolve() / "backups":
        raise ValueError("The backup directory must not be redirected outside the data directory.")
    backups: list[tuple[str, Path]] = []
    for candidate in directory.iterdir():
        if candidate.is_symlink() or not re.fullmatch(r"backup_[0-9a-f]{32}", candidate.name):
            continue
        if candidate.resolve().parent != directory.resolve():
            continue
        try:
            manifest = json.loads((candidate / "manifest.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if manifest.get("schema_version") == "zeek.backup/1":
            backups.append((manifest["created_at"], candidate))
    for _, candidate in sorted(backups, reverse=True)[retain:]:
        shutil.rmtree(candidate)
