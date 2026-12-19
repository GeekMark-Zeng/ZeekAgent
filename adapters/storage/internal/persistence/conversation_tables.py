"""Workspace and full-history tables, separate from graph execution state."""

from typing import Any

from sqlalchemy import (
    JSON,
    Column,
    ForeignKey,
    Index,
    Integer,
    String,
    Table,
    UniqueConstraint,
)
from sqlalchemy.sql import ColumnElement

from zeekagent.adapters.storage.internal.persistence.tables import metadata


def resource_columns() -> list[Column[Any]]:
    return [
        Column("id", String, primary_key=True),
        Column("version", Integer, nullable=False, server_default="1"),
        Column("created_at", String, nullable=False),
        Column("updated_at", String, nullable=False),
    ]


workspaces = Table(
    "zeek_workspaces",
    metadata,
    *resource_columns(),
    Column("canonical_root", String, nullable=False),
    Column("display_name", String, nullable=False),
    Column("display_name_key", String, nullable=False, server_default=""),
    Column("description", String, nullable=False, server_default=""),
    Column("aliases", JSON, nullable=False, server_default="[]"),
    Column("profile_modified_at", String),
    Column("purpose_revision", Integer, nullable=False, server_default="1"),
    Column("directory_edits", Integer, nullable=False, server_default="0"),
    Column("location_epoch", Integer, nullable=False, server_default="1"),
    Column("vcs_kind", String, nullable=False),
    Column("root_identity", JSON, nullable=False),
    Column("configuration_version", Integer, nullable=False, server_default="1"),
    Column("archived_at", String),
    Column("deleted_at", String),
)

Index(
    "uq_zeek_workspace_active_root",
    workspaces.c.canonical_root,
    unique=True,
    sqlite_where=workspaces.c.deleted_at.is_(None),
)
live_workspace_name_index = Index(
    "ix_zeek_workspaces_live_label",
    workspaces.c.display_name_key,
    workspaces.c.id,
    sqlite_where=workspaces.c.archived_at.is_(None) & workspaces.c.deleted_at.is_(None),
)

# Each row identifies one continuous confirmation of an alias in the workspace registry.
workspace_aliases = Table(
    "zeek_workspace_aliases",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("workspace_id", String, ForeignKey(workspaces.c.id), nullable=False),
    Column("alias_key", String, nullable=False),
    UniqueConstraint("workspace_id", "alias_key"),
    sqlite_autoincrement=True,
)
Index("ix_workspace_alias_owners", workspace_aliases.c.alias_key, workspace_aliases.c.workspace_id)


def workspace_binding_revision() -> ColumnElement[int]:
    # Resource ETags include edits to labels. Such edits cannot move an already bound task.
    return workspaces.c.version - workspaces.c.directory_edits


live_workspace_path_index = Index(
    "ix_zeek_workspaces_live_path",
    workspaces.c.canonical_root.collate("NOCASE"),
    sqlite_where=workspaces.c.archived_at.is_(None) & workspaces.c.deleted_at.is_(None),
)

sessions = Table(
    "zeek_sessions",
    metadata,
    *resource_columns(),
    Column("workspace_id", String, ForeignKey("zeek_workspaces.id")),
    Column("title", String, nullable=False),
    Column("model_ref", String),
    Column("reasoning_effort", String),
    Column("permission_level", String, nullable=False, server_default="workspace_full"),
    Column("execution_mode", String, nullable=False),
    Column("parent_session_id", String, ForeignKey("zeek_sessions.id")),
    Column("working_copy_id", String),
    Column("active_run_id", String),
    Column("archived_at", String),
    Column("deleted_at", String),
    Column("purged_at", String),
    Column("deletion_job_id", String),
    Column("context_epoch", Integer, nullable=False, server_default="0"),
    Column("context_revision", Integer, nullable=False, server_default="0"),
)
live_workspace_sessions_index = Index(
    "ix_zeek_sessions_live_workspace",
    sessions.c.workspace_id,
    sessions.c.id,
    sqlite_where=sessions.c.archived_at.is_(None) & sessions.c.deleted_at.is_(None),
)

turns = Table(
    "zeek_turns",
    metadata,
    *resource_columns(),
    Column("session_id", String, ForeignKey("zeek_sessions.id"), nullable=False),
    Column("ordinal", Integer, nullable=False),
    Column("status", String, nullable=False),
    Column("input_json", JSON, nullable=False),
    Column("effective_run_id", String),
    UniqueConstraint("session_id", "ordinal", name="uq_zeek_turn_ordinal"),
)

messages = Table(
    "zeek_messages",
    metadata,
    *resource_columns(),
    Column("owner_session_id", String, ForeignKey("zeek_sessions.id"), nullable=False),
    Column("turn_id", String, ForeignKey("zeek_turns.id")),
    Column("invocation_id", String),
    Column("attempt_id", String),
    Column("role", String, nullable=False),
    Column("agent_name", String),
    Column("content_json", JSON, nullable=False),
    Column("content_digest", String, nullable=False),
    Column("status", String, nullable=False),
    Column("source_ids", JSON, nullable=False),
)

session_messages = Table(
    "zeek_session_messages",
    metadata,
    Column("session_id", String, ForeignKey("zeek_sessions.id"), primary_key=True),
    Column("ordinal", Integer, primary_key=True),
    Column("message_id", String, ForeignKey("zeek_messages.id"), nullable=False),
    Column("inherited_from", String, ForeignKey("zeek_sessions.id")),
    Column("frozen_version", Integer),
    Column("context_epoch", Integer, nullable=False, server_default="0"),
)

message_versions = Table(
    "zeek_message_versions",
    metadata,
    # FTS row IDs must remain stable when VACUUM rebuilds the database.
    Column("search_id", Integer, primary_key=True),
    Column("message_id", String, ForeignKey("zeek_messages.id"), nullable=False),
    Column("version", Integer, nullable=False),
    Column("snapshot_json", JSON, nullable=False),
    UniqueConstraint("message_id", "version", name="uq_zeek_message_version"),
)
