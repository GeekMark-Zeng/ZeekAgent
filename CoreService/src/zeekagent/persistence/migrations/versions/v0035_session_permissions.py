"""Move each existing conversation's effective authority into session state."""

import json

import sqlalchemy as sa
from alembic import op

revision = "0035_session_permissions"
down_revision = "0034_resource_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("zeek_sessions", sa.Column("permission_level", sa.String()))
    connection = op.get_bind()
    rows = connection.exec_driver_sql(
        "SELECT s.id, (SELECT c.snapshot_json FROM zeek_runs r "
        "JOIN zeek_config_snapshots c ON c.id = r.config_snapshot_id "
        "WHERE r.session_id = s.id ORDER BY r.created_at DESC LIMIT 1) "
        "FROM zeek_sessions s"
    ).all()
    levels = ["workspace_readonly", "workspace_full", "full"]
    for identifier, raw in rows:
        snapshot = json.loads(raw) if raw else {}
        permissions = snapshot.get("tool_permissions") or {}
        values = [
            permissions.get(scope, {}).get(key, default)
            for scope in ("user", "workspace")
            for key, default in (("automatic_level", "workspace_full"), ("max_level", "full"))
        ]
        level = min((value if value in levels else levels[0] for value in values), key=levels.index)
        connection.exec_driver_sql(
            "UPDATE zeek_sessions SET permission_level = ? WHERE id = ?", (level, identifier)
        )


def downgrade() -> None:
    raise RuntimeError("Restore a verified backup to use an older service version.")
