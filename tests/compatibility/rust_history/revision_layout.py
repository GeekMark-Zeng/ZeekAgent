"""Construct supported legacy layouts around the same service-produced business records.

The deltas follow the released storage declarations and the offline installer, from
4919b04 (current-10) through c87b17e (current-26). No old executable or Git checkout
is needed. These helpers work only on a freshly generated test profile.
"""

import json
import sqlite3
from contextlib import closing

from zeekagent.adapters.storage.internal.persistence import database_schema
from zeekagent.adapters.storage.internal.persistence.checkpoint_codec import STORAGE_TYPE
from zeekagent.adapters.storage.internal.persistence.checkpoint_payload_validation import (
    load_verified_payload,
    validate_payloads,
)
from zeekagent.adapters.storage.internal.persistence.hyperagent import tables
from zeekagent.adapters.storage.internal.persistence.hyperagent.settings import MODEL_SETTING

TABLES = {
    12: tables.INITIAL_COORDINATION_TABLES,
    13: (tables.target_resolutions,),
    14: tables.PLAN_TABLES,
    15: tables.HANDOFF_TABLES,
    16: (tables.source_spans,),
    17: (tables.setting_changes,),
    18: tables.REPORT_TABLES,
    19: (tables.workspace_aliases,),
    20: tables.PROFILE_TABLES,
    21: (tables.run_grants,),
    22: tables.CONTEXT_TABLES,
    24: (tables.conversations, tables.conversation_goals),
    25: (tables.conversation_turns,),
}

INDEXES = {
    12: (
        "ix_zeek_artifacts_snapshot_id",
        "ix_zeek_continuations_queued",
        "ix_zeek_sessions_live_workspace",
        "ix_zeek_jobs_queued_ordinal",
        "ix_zeek_runs_queued_session",
    ),
    13: ("ix_zeek_workspaces_live_path",),
    14: ("uq_hyper_requirement_scope", "ix_hyper_items_workspace_page"),
    17: (
        "ix_hyper_publication_source",
        "ix_hyper_grant_readers",
        "ix_hyper_items_execution_scope",
        "ix_hyper_assignment_history",
        "ix_hyper_superseded_handoffs",
        "ix_hyper_transition_action",
        "ix_hyper_transition_cause",
    ),
    18: (
        "ix_zeek_pending_approval_run",
        "ix_hyper_input_recipients",
        "ix_hyper_notice_page",
        "ix_hyper_goal_notice_page",
        "ix_hyper_notice_unread",
        "ix_hyper_notice_members",
        "ix_hyper_pending_workspace_choice",
        "ix_zeek_jobs_status_kind",
        "ix_zeek_pending_question_run",
    ),
    19: ("ix_zeek_workspaces_live_label",),
    20: ("ix_hyper_directory_result_date", "ix_hyper_directory_delivery_date"),
    23: ("ix_zeek_memory_owner",),
    24: (
        "ix_hyper_dispatch_group_rank",
        "ix_hyper_items_bound_objective_session",
        "ix_hyper_input_strategy_epoch",
        "ix_hyper_dependency_producers",
        "ix_hyper_last_dispatch",
        "ix_hyper_last_objective_dispatch",
        "ix_hyper_notice_subject",
        "ix_hyper_items_objective_state_page",
        "ix_hyper_items_workspace_state_page",
        "ix_hyper_goal_progress_date",
        "ix_zeek_job_plan_summary",
        "ix_zeek_unknown_run_operations",
        "ix_zeek_running_run_operations",
        "ix_zeek_browser_evidence_by_operation",
        "ix_zeek_live_run_processes",
    ),
}

PROFILE_COLUMNS = {
    "display_name_key",
    "description",
    "aliases",
    "profile_modified_at",
    "directory_edits",
    "location_epoch",
}
PAYLOAD_TABLES = {"zeek_checkpoint_parts", "zeek_checkpoint_chunks", "zeek_checkpoint_payloads"}
GRAPH_PAYLOADS = (("checkpoints", "checkpoint"), ("writes", "value"))


def columns(db, table):
    return {item[1] for item in db.execute(f"PRAGMA table_info({table})")}


def uncompressed(db):
    # Reconstruct the actual serializer bytes, including every pending graph
    # write. Synthesizing an empty checkpoint would discard the execution.
    assert validate_payloads(db) > 0
    for table, field in GRAPH_PAYLOADS:
        rows = db.execute(
            f"SELECT rowid,{field} FROM {table} WHERE type=?", (STORAGE_TYPE,)
        ).fetchall()
        assert rows
        for row, digest in rows:
            kind, original = load_verified_payload(db, digest)
            db.execute(f"UPDATE {table} SET type=?, {field}=? WHERE rowid=?", (kind, original, row))
        assert not db.execute(f"SELECT 1 FROM {table} WHERE type=?", (STORAGE_TYPE,)).fetchone()
    assert not db.execute("SELECT 1 FROM zeek_checkpoint_payloads WHERE refs<>0").fetchone()
    for table in ("writes", "checkpoints"):
        for operation in ("insert", "update", "delete"):
            db.execute(f"DROP TRIGGER zeek_{table}_{operation}")
    for table in ("parts", "chunks", "payloads"):
        db.execute(f"DROP TABLE zeek_checkpoint_{table}")


def goal_backed_conversations(db):
    # In c9cedd9 every conversation had an objective. The later empty-chat
    # schema and turns table are installed together by upgrade_conversations.
    db.execute("DROP TABLE zeek_hyper_conversations")
    db.execute(
        "CREATE TABLE zeek_hyper_conversations("
        "id VARCHAR NOT NULL PRIMARY KEY,"
        "first_objective_id VARCHAR NOT NULL UNIQUE REFERENCES zeek_hyper_objectives(id),"
        "latest_objective_id VARCHAR NOT NULL REFERENCES zeek_hyper_objectives(id),"
        "objective_count INTEGER NOT NULL CHECK(objective_count>0),updated_at VARCHAR NOT NULL)"
    )
    db.execute(
        "CREATE INDEX ix_hyper_conversations_recent ON zeek_hyper_conversations(updated_at,id)"
    )


def construct(db, revision):
    assert db.execute("SELECT version_num FROM zeek_schema_version").fetchall() == [("current-26",)]
    assert 10 <= revision <= 26
    if revision == 26:
        return
    assert tuple(t for group in TABLES.values() for t in group) == tables.COORDINATION_TABLES
    assert all(
        not db.execute(f'SELECT 1 FROM "{t.name}"').fetchone() for t in tables.COORDINATION_TABLES
    )
    if revision == 10:
        uncompressed(db)
    db.execute("ALTER TABLE writes DROP COLUMN task_path")
    db.execute(
        "UPDATE zeek_service_meta SET value_json=? WHERE key='framework_versions'",
        (json.dumps(database_schema.PREVIOUS_FRAMEWORK),),
    )
    if revision < 23:
        db.execute("DELETE FROM zeek_service_meta WHERE key=?", (MODEL_SETTING,))
    for introduced, indexes in INDEXES.items():
        if revision < introduced:
            for index in indexes:
                db.execute(f'DROP INDEX IF EXISTS "{index}"')
    for introduced, group in reversed(TABLES.items()):
        if revision < introduced:
            for table in reversed(group):
                db.execute(f'DROP TABLE "{table.name}"')
    if revision == 24:
        goal_backed_conversations(db)
    if revision < 20:
        db.execute("ALTER TABLE zeek_workspaces DROP COLUMN purpose_revision")
    if revision < 19:
        for column in sorted(PROFILE_COLUMNS):
            db.execute(f"ALTER TABLE zeek_workspaces DROP COLUMN {column}")
        if revision >= 12:
            db.execute("ALTER TABLE zeek_hyper_inputs DROP COLUMN alias_cutoff")
            db.execute("ALTER TABLE zeek_hyper_inputs DROP COLUMN profile_edit")
        if revision >= 13:
            db.execute(
                "CREATE INDEX ix_zeek_workspaces_live_name "
                "ON zeek_workspaces(display_name COLLATE NOCASE,id) "
                "WHERE archived_at IS NULL AND deleted_at IS NULL"
            )
    db.execute("UPDATE zeek_schema_version SET version_num=?", (f"current-{revision}",))


def assert_layout(db, revision):
    names = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    indexes = {name for (name,) in db.execute("SELECT name FROM sqlite_master WHERE type='index'")}
    assert db.execute("PRAGMA quick_check").fetchall() == [("ok",)]
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    for introduced, group in TABLES.items():
        for table in group:
            assert (table.name in names) == (revision >= introduced), table.name
    for introduced, group in INDEXES.items():
        for index in group:
            assert (index in indexes) == (revision >= introduced), index
    assert ("ix_zeek_workspaces_live_name" in indexes) == (13 <= revision < 19)
    # The fixture represents a new installation at the end of each revision.
    # c5a88ab introduced explicit opt-in during current-23. The harness selector
    # was added during current-26.
    configured = db.execute(
        "SELECT 1 FROM zeek_service_meta WHERE key=?", (MODEL_SETTING,)
    ).fetchone()
    assert bool(configured) == (revision >= 23)
    selectors = db.execute("SELECT json_type(snapshot_json,'$.harness') FROM zeek_config_snapshots")
    assert selectors.fetchall() == [("object" if revision == 26 else None,)]
    assert ("task_path" in columns(db, "writes")) == (revision == 26)
    for table, _ in GRAPH_PAYLOADS:
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone()[0] > 1
        compressed = db.execute(
            f"SELECT count(*) FROM {table} WHERE type=?", (STORAGE_TYPE,)
        ).fetchone()[0]
        assert (compressed > 0) == (revision >= 11)
    assert names.intersection(PAYLOAD_TABLES) == (PAYLOAD_TABLES if revision >= 11 else set())
    (metadata,) = db.execute(
        "SELECT value_json FROM zeek_service_meta WHERE key='framework_versions'"
    ).fetchone()
    expected = (
        database_schema.PREVIOUS_FRAMEWORK
        if revision < 26
        else database_schema.framework_versions()
    )
    assert json.loads(metadata) == expected
    workspace = columns(db, "zeek_workspaces")
    assert workspace.intersection(PROFILE_COLUMNS) == (PROFILE_COLUMNS if revision >= 19 else set())
    assert ("purpose_revision" in workspace) == (revision >= 20)
    if revision >= 12:
        for field in ("alias_cutoff", "profile_edit"):
            assert (field in columns(db, "zeek_hyper_inputs")) == (revision >= 19)
    if revision >= 24:
        schema = {r[1]: r[3] for r in db.execute("PRAGMA table_info(zeek_hyper_conversations)")}
        assert schema["first_objective_id"] == int(revision == 24)
        assert ("title" in schema) == (revision >= 25)


def historical_copy(development, revision):
    source = development.profile / "zeek.db"
    with closing(sqlite3.connect(source)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        construct(db, revision)
        assert_layout(db, revision)
    return source
