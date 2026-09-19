"""Existing permissions become independent session choices during schema upgrade."""

import json

import pytest
from alembic import command
from sqlalchemy import create_engine

from zeekagent.persistence.upgrades import migration_config


@pytest.mark.parametrize(
    "maximum,automatic,expected",
    [
        ("workspace_readonly", "full", "workspace_readonly"),
        ("full", "workspace_full", "workspace_full"),
        ("full", "full", "full"),
    ],
)
def test_latest_permission_bounds_are_migrated_to_the_session(
    tmp_path, maximum, automatic, expected
):
    engine = create_engine("sqlite:///" + str(tmp_path / "zeek.db"))
    with engine.begin() as connection:
        config = migration_config()
        config.attributes["connection"] = connection
        command.upgrade(config, "0034_resource_lifecycle")
        connection.exec_driver_sql(
            "INSERT INTO zeek_sessions "
            "(id,created_at,updated_at,title,default_agent,execution_mode) "
            "VALUES ('s','2026-09-20','2026-09-20','Keep','build','trusted_local')"
        )
        connection.exec_driver_sql(
            "INSERT INTO zeek_turns "
            "(id,created_at,updated_at,session_id,ordinal,status,input_json) "
            "VALUES ('t','2026-09-20','2026-09-20','s',1,'completed','{}')"
        )
        connection.exec_driver_sql(
            "INSERT INTO zeek_graph_threads "
            "(thread_id,session_id,graph_version,config_digest,status) "
            "VALUES ('g','s','v1','digest','ready')"
        )
        snapshot = {
            "tool_permissions": {
                "user": {"max_level": maximum, "automatic_level": automatic},
                "workspace": {"max_level": "full", "automatic_level": "full"},
            }
        }
        connection.exec_driver_sql(
            "INSERT INTO zeek_config_snapshots (id,digest,snapshot_json,created_at) "
            "VALUES (?,?,?,?)",
            ("c", "digest", json.dumps(snapshot), "2026-09-20"),
        )
        connection.exec_driver_sql(
            "INSERT INTO zeek_runs (id,created_at,updated_at,session_id,turn_id,thread_id,"
            "config_snapshot_id,generation,status,snapshot_json) VALUES "
            "('r','2026-09-20','2026-09-20','s','t','g','c',1,'succeeded','{}')"
        )
        command.upgrade(config, "head")
        assert (
            connection.exec_driver_sql("SELECT permission_level FROM zeek_sessions").scalar_one()
            == expected
        )
        assert (
            json.loads(
                connection.exec_driver_sql(
                    "SELECT snapshot_json FROM zeek_config_snapshots"
                ).scalar_one()
            )
            == snapshot
        )
        assert connection.exec_driver_sql("PRAGMA foreign_key_check").all() == []
    engine.dispose()
