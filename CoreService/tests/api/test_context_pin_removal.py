"""Message pinning is not part of the current context API or database format."""

from sqlalchemy import inspect

from tests.api.test_artifacts import app as app
from tests.api.test_artifacts import client as client


async def test_context_api_has_no_message_pin_endpoints(app, client):
    path = "/api/v1/sessions/unused/context/pins"
    assert (await client.get(path)).status_code == 404
    assert (await client.put(path, json={"message_ids": []})).status_code == 404
    assert all("/context/pins" not in route for route in app.openapi()["paths"])


async def test_current_database_does_not_store_message_pin_state(app):
    async with app.state.connections.business.engine.connect() as connection:
        tables, sessions, messages = await connection.run_sync(
            lambda conn: (
                inspect(conn).get_table_names(),
                inspect(conn).get_columns("zeek_sessions"),
                inspect(conn).get_columns("zeek_session_messages"),
            )
        )
    assert "zeek_context_pin_sets" not in tables
    assert "pin_version" not in {column["name"] for column in sessions}
    assert "pinned" not in {column["name"] for column in messages}
