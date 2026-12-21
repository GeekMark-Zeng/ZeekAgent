-- The existing resource names and ownership keys are preserved for offline migration.
CREATE TABLE zeek_workspaces(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    canonical_root TEXT NOT NULL,
    display_name TEXT NOT NULL,
    display_name_key TEXT NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    aliases TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(aliases)),
    profile_modified_at TEXT,
    purpose_revision INTEGER NOT NULL DEFAULT 1,
    directory_edits INTEGER NOT NULL DEFAULT 0,
    location_epoch INTEGER NOT NULL DEFAULT 1,
    vcs_kind TEXT NOT NULL CHECK(vcs_kind IN ('git','none')),
    root_identity TEXT NOT NULL CHECK(json_valid(root_identity)),
    configuration_version INTEGER NOT NULL DEFAULT 1,
    archived_at TEXT,
    deleted_at TEXT
) STRICT;
CREATE UNIQUE INDEX ix_zeek_live_workspace_root ON zeek_workspaces(canonical_root COLLATE NOCASE)
    WHERE deleted_at IS NULL;
CREATE TABLE zeek_workspace_aliases(
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    alias_key TEXT NOT NULL UNIQUE,
    workspace_id TEXT NOT NULL REFERENCES zeek_workspaces(id)
) STRICT;
CREATE INDEX ix_zeek_alias_owner ON zeek_workspace_aliases(workspace_id);

CREATE TABLE zeek_sessions(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    workspace_id TEXT REFERENCES zeek_workspaces(id),
    title TEXT NOT NULL,
    model_ref TEXT,
    reasoning_effort TEXT,
    permission_level TEXT NOT NULL CHECK(permission_level IN ('workspace_readonly','workspace_full','full')),
    permission_revision INTEGER NOT NULL DEFAULT 1 CHECK(permission_revision>0),
    execution_mode TEXT NOT NULL CHECK(execution_mode IN ('trusted_local','isolated')),
    parent_session_id TEXT REFERENCES zeek_sessions(id),
    working_copy_id TEXT,
    active_run_id TEXT,
    archived_at TEXT,
    deleted_at TEXT,
    purged_at TEXT,
    deletion_job_id TEXT,
    context_epoch INTEGER NOT NULL DEFAULT 0,
    context_revision INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE INDEX ix_zeek_live_workspace_sessions ON zeek_sessions(workspace_id,id)
    WHERE deleted_at IS NULL AND archived_at IS NULL;
CREATE INDEX ix_session_parent ON zeek_sessions(parent_session_id);

-- Keep in-flight reads bound to authority changes, including temporary
-- revocations. A generated title and run progress do not alter authority.
CREATE TRIGGER zeek_session_authority AFTER UPDATE OF permission_level,workspace_id,working_copy_id,
    execution_mode,archived_at,deleted_at ON zeek_sessions
WHEN OLD.permission_level<>NEW.permission_level OR OLD.workspace_id IS NOT NEW.workspace_id
    OR OLD.working_copy_id IS NOT NEW.working_copy_id OR OLD.execution_mode<>NEW.execution_mode
    OR (OLD.archived_at IS NULL)<>(NEW.archived_at IS NULL) OR OLD.deleted_at IS NOT NEW.deleted_at
BEGIN
    UPDATE zeek_sessions SET permission_revision=OLD.permission_revision+1 WHERE id=NEW.id;
END;

CREATE TABLE zeek_turns(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    ordinal INTEGER NOT NULL CHECK(ordinal>0),
    status TEXT NOT NULL CHECK(status IN ('queued','active','completed','failed','cancelled')),
    input_json TEXT NOT NULL CHECK(json_valid(input_json)),
    effective_run_id TEXT,
    UNIQUE(session_id,ordinal),
    UNIQUE(session_id,id)
) STRICT;
CREATE TABLE zeek_messages(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    owner_session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    turn_id TEXT,
    invocation_id TEXT,
    attempt_id TEXT,
    role TEXT NOT NULL CHECK(role IN ('user','assistant','tool','coordinator','system')),
    agent_name TEXT,
    content_json TEXT NOT NULL CHECK(json_valid(content_json)),
    content_digest TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('streaming','completed','failed','superseded')),
    source_ids TEXT NOT NULL CHECK(json_valid(source_ids)),
    FOREIGN KEY(owner_session_id,turn_id) REFERENCES zeek_turns(session_id,id)
) STRICT;
CREATE INDEX ix_zeek_message_owner ON zeek_messages(owner_session_id,turn_id);
CREATE TABLE zeek_message_versions(
    search_id INTEGER PRIMARY KEY AUTOINCREMENT,
    message_id TEXT NOT NULL REFERENCES zeek_messages(id),
    version INTEGER NOT NULL CHECK(version>0),
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
    token_count INTEGER NOT NULL DEFAULT 0,
    UNIQUE(message_id,version)
) STRICT;
CREATE INDEX ix_message_seek ON zeek_message_versions(message_id,search_id);
CREATE TABLE zeek_session_messages(
    link_seq INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    ordinal INTEGER NOT NULL CHECK(ordinal>0),
    message_id TEXT NOT NULL REFERENCES zeek_messages(id),
    inherited_from TEXT REFERENCES zeek_sessions(id),
    frozen_version INTEGER,
    context_visible INTEGER NOT NULL DEFAULT 1 CHECK(context_visible IN (0,1)),
    context_epoch INTEGER NOT NULL DEFAULT 0,
    UNIQUE(session_id,ordinal),
    UNIQUE(session_id,message_id),
    FOREIGN KEY(message_id,frozen_version) REFERENCES zeek_message_versions(message_id,version)
) STRICT;
CREATE INDEX ix_message_members ON zeek_session_messages(message_id,session_id);
CREATE VIRTUAL TABLE zeek_message_search USING fts5(tokens, content='', contentless_delete=1,
    tokenize='unicode61 remove_diacritics 2');
CREATE VIRTUAL TABLE zeek_search_occurrences USING fts5vocab(zeek_message_search, instance);

CREATE TABLE zeek_config_snapshots(
    id TEXT PRIMARY KEY,
    digest TEXT NOT NULL,
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
    created_at TEXT NOT NULL
) STRICT;
CREATE TABLE zeek_graph_threads(
    thread_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    graph_version TEXT NOT NULL,
    config_digest TEXT NOT NULL,
    status TEXT NOT NULL,
    UNIQUE(session_id,thread_id)
) STRICT;
CREATE TABLE zeek_runs(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    turn_id TEXT NOT NULL,
    thread_id TEXT NOT NULL,
    config_snapshot_id TEXT NOT NULL REFERENCES zeek_config_snapshots(id),
    generation INTEGER NOT NULL CHECK(generation>0),
    status TEXT NOT NULL,
    slot_session_id TEXT UNIQUE REFERENCES zeek_sessions(id),
    worker_owner TEXT,
    active_since TEXT,
    clock_epoch TEXT,
    clock_last_ns INTEGER,
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
    CHECK(slot_session_id IS NULL OR slot_session_id=session_id),
    CHECK(status NOT IN ('queued','succeeded','failed','cancelled') OR slot_session_id IS NULL),
    FOREIGN KEY(session_id,thread_id) REFERENCES zeek_graph_threads(session_id,thread_id),
    FOREIGN KEY(session_id,turn_id) REFERENCES zeek_turns(session_id,id)
) STRICT;
CREATE INDEX ix_zeek_runs_queue ON zeek_runs(status,created_at,id);
CREATE INDEX ix_zeek_runs_queued_session ON zeek_runs(session_id,turn_id) WHERE status='queued';
CREATE INDEX ix_zeek_runs_turn ON zeek_runs(turn_id,created_at);
CREATE TABLE zeek_developments(
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    status TEXT NOT NULL,
    revision INTEGER NOT NULL,
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json))
) STRICT;
CREATE INDEX ix_development_session ON zeek_developments(session_id);
CREATE TABLE zeek_development_executions(
    run_id TEXT PRIMARY KEY,
    development_id TEXT NOT NULL REFERENCES zeek_developments(id),
    epoch INTEGER NOT NULL,
    status TEXT NOT NULL
) STRICT;
CREATE INDEX ix_development_runs ON zeek_development_executions(development_id,epoch);

CREATE TABLE zeek_jobs(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    ordinal INTEGER NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    status TEXT NOT NULL,
    run_id TEXT REFERENCES zeek_runs(id),
    attempts INTEGER NOT NULL,
    worker_token TEXT,
    recovery_policy TEXT NOT NULL,
    payload_json TEXT NOT NULL CHECK(json_valid(payload_json)),
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json))
) STRICT;
CREATE INDEX ix_zeek_jobs_queued_ordinal ON zeek_jobs(ordinal) WHERE status='queued';
CREATE TABLE zeek_transfer_receipts(
    job_id TEXT PRIMARY KEY REFERENCES zeek_jobs(id),
    workspace_id TEXT NOT NULL REFERENCES zeek_workspaces(id),
    digest TEXT NOT NULL,
    receipt_json TEXT NOT NULL CHECK(json_type(receipt_json)='object')
) STRICT;
CREATE INDEX ix_jobs_run ON zeek_jobs(run_id);
CREATE INDEX ix_jobs_title_owner ON zeek_jobs(json_extract(payload_json,'$.session_id'),ordinal)
    WHERE kind='session_title';
CREATE TABLE zeek_working_copies(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    workspace_id TEXT NOT NULL REFERENCES zeek_workspaces(id),
    session_id TEXT NOT NULL UNIQUE REFERENCES zeek_sessions(id),
    job_id TEXT NOT NULL UNIQUE REFERENCES zeek_jobs(id),
    status TEXT NOT NULL,
    capture_job_id TEXT,
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json))
) STRICT;

-- Recovery of a cleanup never depends on rediscovering already removed parents.
CREATE TABLE zeek_reclamations(
    job_id TEXT PRIMARY KEY REFERENCES zeek_jobs(id),
    session_id TEXT NOT NULL UNIQUE REFERENCES zeek_sessions(id),
    phase INTEGER NOT NULL,
    removed INTEGER NOT NULL DEFAULT 0,
    shared INTEGER NOT NULL DEFAULT 0,
    artifacts INTEGER NOT NULL DEFAULT 0,
    snapshots INTEGER NOT NULL DEFAULT 0,
    blobs INTEGER NOT NULL DEFAULT 0,
    copies INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE TABLE zeek_reclamation_members(
    job_id TEXT NOT NULL REFERENCES zeek_reclamations(job_id) ON DELETE CASCADE,
    kind TEXT NOT NULL,
    id TEXT NOT NULL,
    PRIMARY KEY(job_id,kind,id)
) STRICT, WITHOUT ROWID;
CREATE INDEX ix_reclamation_role ON zeek_reclamation_members(job_id,id);

CREATE TABLE zeek_fork_anchors(
    id TEXT PRIMARY KEY,
    source_session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    message_id TEXT,
    message_ordinal INTEGER NOT NULL,
    message_version INTEGER,
    snapshot_id TEXT NOT NULL REFERENCES zeek_snapshots(id),
    exact INTEGER NOT NULL CHECK(exact IN (0,1)),
    created_at TEXT NOT NULL
) STRICT;
CREATE INDEX ix_fork_anchors_session ON zeek_fork_anchors(source_session_id,message_ordinal,id);
CREATE TABLE zeek_copy_snapshot_cursors(
    working_copy_id TEXT PRIMARY KEY REFERENCES zeek_working_copies(id),
    effect_epoch INTEGER NOT NULL,
    snapshot_epoch INTEGER,
    snapshot_id TEXT REFERENCES zeek_snapshots(id)
) STRICT;
CREATE TABLE zeek_fork_previews(
    id TEXT PRIMARY KEY,
    source_session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    expires_at TEXT NOT NULL,
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
    payload_json TEXT NOT NULL CHECK(json_valid(payload_json))
) STRICT;
CREATE INDEX ix_fork_previews_session ON zeek_fork_previews(source_session_id,expires_at);

CREATE TABLE zeek_share_previews(
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    workspace_id TEXT REFERENCES zeek_workspaces(id),
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
    job_id TEXT,
    publish_request_json TEXT,
    accepted_json TEXT
) STRICT;
CREATE INDEX ix_share_session ON zeek_share_previews(session_id);
CREATE TABLE zeek_share_scopes(
    preview_id TEXT PRIMARY KEY REFERENCES zeek_share_previews(id) ON DELETE CASCADE,
    revision INTEGER NOT NULL CHECK(revision>0),
    epoch TEXT NOT NULL
) STRICT;

CREATE TABLE zeek_development_baselines(
    development_id TEXT NOT NULL REFERENCES zeek_developments(id),
    root_key TEXT NOT NULL,
    snapshot_id TEXT NOT NULL REFERENCES zeek_snapshots(id),
    PRIMARY KEY(development_id,root_key)
) STRICT;
CREATE TABLE zeek_changesets(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    working_copy_id TEXT NOT NULL REFERENCES zeek_working_copies(id),
    workspace_id TEXT NOT NULL REFERENCES zeek_workspaces(id),
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json))
) STRICT;
CREATE INDEX ix_changesets_copy ON zeek_changesets(working_copy_id,created_at,id);
CREATE TABLE zeek_changeset_files(
    changeset_id TEXT NOT NULL REFERENCES zeek_changesets(id) ON DELETE CASCADE,
    file_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
    PRIMARY KEY(changeset_id,file_id),
    UNIQUE(changeset_id,ordinal)
) STRICT;
CREATE TRIGGER changeset_saved AFTER INSERT ON zeek_changesets BEGIN
   INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
   VALUES('changeset',NEW.id,NEW.working_copy_id,NEW.session_id,NEW.created_at,0,0,NEW.snapshot_json);
END;
CREATE TRIGGER changeset_removed AFTER DELETE ON zeek_changesets BEGIN
   DELETE FROM zeek_catalog_versions WHERE kind='changeset' AND id=OLD.id;
   UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
END;
CREATE TABLE zeek_replay_previews(
    id TEXT PRIMARY KEY,
    source_run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    expires_at TEXT NOT NULL,
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
    payload_json TEXT NOT NULL CHECK(json_valid(payload_json))
) STRICT;
CREATE INDEX ix_replay_previews_run ON zeek_replay_previews(source_run_id);

CREATE TABLE zeek_replay_sources(
    preview_id TEXT NOT NULL REFERENCES zeek_replay_previews(id) ON DELETE CASCADE,
    message_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    digest TEXT NOT NULL,
    PRIMARY KEY(preview_id,message_id),
    FOREIGN KEY(message_id,version) REFERENCES zeek_message_versions(message_id,version)
) STRICT;
CREATE INDEX ix_replay_source_version ON zeek_replay_sources(message_id,version);
