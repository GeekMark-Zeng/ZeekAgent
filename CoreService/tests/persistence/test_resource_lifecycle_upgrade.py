"""Upgrade a populated pre-lifecycle database without losing FK-linked records."""

import sqlite3
from contextlib import closing

from alembic import command
from sqlalchemy import create_engine

from zeekagent.config import AppSettings
from zeekagent.persistence.connections import Connections
from zeekagent.persistence.upgrades import migration_config


async def test_upgrade_preserves_populated_workspace_session_and_fk_integrity(tmp_path):
    path = tmp_path / "zeek.db"
    engine = create_engine("sqlite:///" + str(path))
    with engine.begin() as connection:
        config = migration_config()
        config.attributes["connection"] = connection
        command.upgrade(config, "0033_installations")
        connection.exec_driver_sql(
            "INSERT INTO zeek_workspaces "
            "(id,created_at,updated_at,canonical_root,display_name,vcs_kind,root_identity) "
            "VALUES ('workspace_old','2026-09-19','2026-09-19','/project','Old','none','{}')"
        )
        connection.exec_driver_sql(
            "INSERT INTO zeek_sessions "
            "(id,created_at,updated_at,workspace_id,title,default_agent,execution_mode) "
            "VALUES ('session_old','2026-09-19','2026-09-19',"
            "'workspace_old','Keep title','build','trusted_local')"
        )
    engine.dispose()
    instance = Connections(AppSettings(data_dir=tmp_path))
    await instance.open()
    try:
        with closing(sqlite3.connect(path)) as connection:
            assert connection.execute(
                "SELECT title,deleted_at,purged_at FROM zeek_sessions"
            ).fetchone() == ("Keep title", None, None)
            assert connection.execute(
                "SELECT archived_at,deleted_at FROM zeek_workspaces"
            ).fetchone() == (None, None)
            assert connection.execute("PRAGMA foreign_key_check").fetchall() == []
            connection.execute("UPDATE zeek_workspaces SET deleted_at='2026-09-19'")
            connection.execute(
                "INSERT INTO zeek_workspaces "
                "(id,created_at,updated_at,canonical_root,display_name,vcs_kind,root_identity) "
                "VALUES ('workspace_new','2026-09-19','2026-09-19','/project','New','none','{}')"
            )
            connection.commit()
        backups = list((tmp_path / "backups").glob("backup_*/zeek.db"))
        assert len(backups) == 1
        with closing(sqlite3.connect(backups[0])) as original:
            assert original.execute("SELECT title FROM zeek_sessions").fetchone() == ("Keep title",)
            assert original.execute("SELECT version_num FROM zeek_schema_version").fetchone() == (
                "0033_installations",
            )
    finally:
        await instance.close()
