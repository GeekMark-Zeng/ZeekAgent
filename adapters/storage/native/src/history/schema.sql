-- A restored database is never a fresh profile. Loading/review block service
-- startup. Imported external effects cannot obtain a fresh execution lease.
CREATE TABLE zeek_history_transfer(
    id INTEGER PRIMARY KEY CHECK(id=1),
    manifest_digest TEXT NOT NULL CHECK(length(manifest_digest)=64),
    manifest_json TEXT NOT NULL CHECK(json_type(manifest_json)='object'),
    stage TEXT NOT NULL CHECK(stage IN ('loading','review','activated')),
    review_digest TEXT,
    review_json TEXT CHECK(json_type(review_json)='object'),
    created_at TEXT NOT NULL,
    activated_at TEXT
) STRICT;
CREATE TABLE zeek_history_rows(
    table_name TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK(ordinal>0),
    entity_json TEXT NOT NULL CHECK(json_type(entity_json)='object'),
    digest TEXT NOT NULL CHECK(length(digest)=64),
    PRIMARY KEY(table_name,ordinal)
) STRICT, WITHOUT ROWID;
CREATE TABLE zeek_history_graph(
    ordinal INTEGER PRIMARY KEY CHECK(ordinal>0),
    kind TEXT NOT NULL,
    owner TEXT NOT NULL,
    namespace TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    digest TEXT NOT NULL,
    source BLOB NOT NULL
) STRICT;
CREATE INDEX ix_history_graph_owner ON zeek_history_graph(owner,namespace,resource_id,kind);
-- Resolve retired private rows without parsing an entire multi-gigabyte
-- imported history while holding the writer.
CREATE TABLE zeek_history_owners(
    identity TEXT NOT NULL,
    table_name TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    PRIMARY KEY(identity,table_name,ordinal),
    FOREIGN KEY(table_name,ordinal) REFERENCES zeek_history_rows(table_name,ordinal) ON DELETE CASCADE
) STRICT, WITHOUT ROWID;
CREATE INDEX ix_history_owner_row ON zeek_history_owners(table_name,ordinal);
CREATE TABLE zeek_history_objects(
    path TEXT PRIMARY KEY,
    size INTEGER NOT NULL CHECK(size>=0),
    sha256 TEXT NOT NULL CHECK(length(sha256)=64)
) STRICT;
CREATE TABLE zeek_history_runs(
    run_id TEXT PRIMARY KEY REFERENCES zeek_runs(id),
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    config_id TEXT NOT NULL REFERENCES zeek_config_snapshots(id),
    source_digest TEXT NOT NULL,
    config_bytes_digest TEXT NOT NULL,
    held INTEGER NOT NULL CHECK(held IN (0,1)),
    held_reason TEXT
) STRICT;
CREATE INDEX ix_history_run_holds ON zeek_history_runs(session_id) WHERE held=1;
CREATE TABLE zeek_history_jobs(
    job_id TEXT PRIMARY KEY REFERENCES zeek_jobs(id),
    held INTEGER NOT NULL CHECK(held IN (0,1))
) STRICT;
CREATE TABLE zeek_history_answers(
    run_id TEXT NOT NULL REFERENCES zeek_history_runs(run_id),
    checkpoint_id TEXT NOT NULL,
    dispatch_id TEXT NOT NULL UNIQUE,
    input_id TEXT NOT NULL UNIQUE REFERENCES zeek_run_inputs(id),
    result_json TEXT NOT NULL CHECK(json_type(result_json)='object'),
    created_at TEXT NOT NULL,
    PRIMARY KEY(run_id,checkpoint_id)
) STRICT;
-- Original envelopes remain immutable. Only a reviewed, exact boundary
-- can be associated with a new, initially dormant native runtime cursor.
CREATE TABLE zeek_history_handoffs(
    run_id TEXT PRIMARY KEY REFERENCES zeek_history_runs(run_id),
    checkpoint_id TEXT NOT NULL,
    invocation_id TEXT NOT NULL UNIQUE REFERENCES zeek_invocations(id),
    previous_ref TEXT NOT NULL CHECK(json_type(previous_ref)='object'),
    source_digest TEXT NOT NULL,
    config_digest TEXT NOT NULL,
    journal_digest TEXT NOT NULL,
    source_messages TEXT NOT NULL CHECK(json_type(source_messages)='object'),
    action_key TEXT,
    approval_id TEXT UNIQUE,
    created_at TEXT NOT NULL
) STRICT;
CREATE TABLE zeek_history_identities(
    workspace_id TEXT PRIMARY KEY REFERENCES zeek_workspaces(id),
    legacy_identity TEXT NOT NULL CHECK(json_valid(legacy_identity)),
    status TEXT NOT NULL CHECK(status IN ('available','deleted','unavailable','changed')),
    native_identity TEXT CHECK(json_valid(native_identity))
) STRICT;

CREATE TABLE zeek_history_snapshot_files(
    manifest_digest TEXT NOT NULL,
    path TEXT NOT NULL,
    hash TEXT,
    size INTEGER NOT NULL,
    executable INTEGER NOT NULL CHECK(executable IN (0,1)),
    PRIMARY KEY(manifest_digest,path)
) STRICT, WITHOUT ROWID;


CREATE TABLE zeek_backup_review(
    id INTEGER PRIMARY KEY CHECK(id=1),
    backup_digest TEXT NOT NULL CHECK(length(backup_digest)=64),
    review_digest TEXT NOT NULL CHECK(length(review_digest)=64),
    review_json TEXT NOT NULL CHECK(json_type(review_json)='object'),
    activated_at TEXT
) STRICT;
