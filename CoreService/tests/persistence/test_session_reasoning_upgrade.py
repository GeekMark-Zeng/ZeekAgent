"""Upgrading a database preserves conversation choices and inherits model defaults."""

from alembic import command
from sqlalchemy import create_engine

from zeekagent.persistence.upgrades import migration_config


def test_existing_sessions_inherit_model_effort_after_upgrade(tmp_path):
    engine = create_engine("sqlite:///" + str(tmp_path / "zeek.db"))
    with engine.begin() as connection:
        config = migration_config()
        config.attributes["connection"] = connection
        command.upgrade(config, "0035_session_permissions")
        connection.exec_driver_sql(
            "INSERT INTO zeek_sessions "
            "(id,created_at,updated_at,title,default_agent,execution_mode,"
            "model_ref,permission_level) "
            "VALUES ('s','2026-09-20','2026-09-20','Keep','plan',"
            "'trusted_local','test/model','full')"
        )
        command.upgrade(config, "head")
        assert connection.exec_driver_sql(
            "SELECT title,default_agent,model_ref,permission_level,reasoning_effort "
            "FROM zeek_sessions"
        ).one() == ("Keep", "plan", "test/model", "full", None)
        assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []
    engine.dispose()
