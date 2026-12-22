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
-- A rowid table keeps the referenced composite key in its own small index.
-- A WITHOUT ROWID parent would force every child-key check through pages
-- containing the original, potentially multi-megabyte JSON bodies.
CREATE TABLE zeek_history_rows(
    table_name TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK(ordinal>0),
    entity_json TEXT NOT NULL CHECK(json_type(entity_json)='object'),
    digest TEXT NOT NULL CHECK(length(digest)=64),
    PRIMARY KEY(table_name,ordinal)
) STRICT;
CREATE TABLE zeek_history_graph(
    ordinal INTEGER PRIMARY KEY CHECK(ordinal>0),
    kind TEXT NOT NULL,
    owner TEXT NOT NULL,
    namespace TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    parent_id TEXT,
    task_id TEXT NOT NULL,
    slot INTEGER NOT NULL,
    full_state INTEGER NOT NULL CHECK(full_state IN (0,1)),
    digest TEXT NOT NULL CHECK(length(digest)=64),
    source BLOB NOT NULL,
    UNIQUE(kind,owner,namespace,resource_id,task_id,slot)
) STRICT;
CREATE INDEX ix_history_graph_owner ON zeek_history_graph(owner,namespace,resource_id,kind);
CREATE UNIQUE INDEX ix_history_graph_resources ON zeek_history_graph(kind,resource_id)
    WHERE kind NOT IN ('checkpoint','write');
CREATE VIEW zeek_history_records AS
    SELECT kind,owner,namespace,resource_id AS id,source FROM zeek_history_graph;
CREATE TABLE zeek_history_chunks(
    ordinal INTEGER PRIMARY KEY CHECK(ordinal>0),
    byte_length INTEGER NOT NULL CHECK(byte_length BETWEEN 1 AND 65536),
    digest BLOB NOT NULL CHECK(length(digest)=32),
    stored BLOB NOT NULL CHECK(length(stored) BETWEEN 1 AND byte_length)
) STRICT;
CREATE TABLE zeek_history_chunk_references(
    record INTEGER NOT NULL REFERENCES zeek_history_graph(ordinal) ON DELETE CASCADE,
    chunk INTEGER NOT NULL REFERENCES zeek_history_chunks(ordinal),
    PRIMARY KEY(record,chunk)
) STRICT, WITHOUT ROWID;
CREATE INDEX ix_history_chunk_owners ON zeek_history_chunk_references(chunk);
CREATE TRIGGER release_unowned_history_block AFTER DELETE ON zeek_history_chunk_references
WHEN NOT EXISTS (SELECT 1 FROM zeek_history_chunk_references WHERE chunk=old.chunk)
BEGIN
    DELETE FROM zeek_history_chunks WHERE ordinal=old.chunk;
END;
CREATE TABLE zeek_history_dependencies(
    ordinal INTEGER NOT NULL REFERENCES zeek_history_graph(ordinal) ON DELETE CASCADE,
    namespace TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    PRIMARY KEY(ordinal,namespace)
) STRICT, WITHOUT ROWID;
-- A validated old retention report explains only a historical predecessor.
-- Required graph dependencies and pending writes can never be waived by it.
CREATE TABLE zeek_history_expired(
    ordinal INTEGER PRIMARY KEY REFERENCES zeek_history_graph(ordinal) ON DELETE CASCADE,
    owner TEXT NOT NULL,
    namespace TEXT NOT NULL,
    predecessor TEXT NOT NULL,
    report_digest TEXT NOT NULL CHECK(length(report_digest)=64),
    UNIQUE(owner,namespace,predecessor)
) STRICT;
-- Resolve retired private rows without parsing an entire multi-gigabyte
-- imported history while holding the writer.
CREATE TABLE zeek_history_owners(
    identity TEXT NOT NULL,
    table_name TEXT NOT NULL,
    ordinal INTEGER NOT NULL,
    PRIMARY KEY(table_name,ordinal,identity),
    FOREIGN KEY(table_name,ordinal) REFERENCES zeek_history_rows(table_name,ordinal) ON DELETE CASCADE
) STRICT, WITHOUT ROWID;
CREATE INDEX ix_history_owner_identity ON zeek_history_owners(identity,table_name,ordinal);
-- The raw attempt exists before its operational projection is materialized.
-- Preserve the source FK during restartable ingest. A later purge of either
-- representation removes all private chunks owned by this exact attempt.
CREATE TABLE zeek_history_stream_chunks(
    first_row INTEGER PRIMARY KEY CHECK(first_row>0),
    attempt_id TEXT NOT NULL,
    source_table TEXT NOT NULL DEFAULT 'zeek_attempts' CHECK(source_table='zeek_attempts'),
    owner_ordinal INTEGER NOT NULL CHECK(owner_ordinal>0),
    row_count INTEGER NOT NULL CHECK(row_count BETWEEN 1 AND 65536),
    raw_bytes INTEGER NOT NULL CHECK(raw_bytes BETWEEN 1 AND 67108864),
    digest BLOB NOT NULL CHECK(length(digest)=32),
    stored BLOB NOT NULL CHECK(length(stored) BETWEEN 1 AND raw_bytes),
    CHECK(raw_bytes<=65536 OR (row_count=1 AND length(stored)=raw_bytes)),
    FOREIGN KEY(source_table,owner_ordinal) REFERENCES zeek_history_rows(table_name,ordinal) ON DELETE CASCADE
) STRICT;
CREATE INDEX ix_history_stream_source ON zeek_history_stream_chunks(source_table,owner_ordinal);
CREATE INDEX ix_history_stream_attempt ON zeek_history_stream_chunks(attempt_id,first_row);
CREATE TRIGGER release_legacy_fragments AFTER DELETE ON zeek_attempts
BEGIN
    DELETE FROM zeek_history_stream_chunks WHERE attempt_id=old.id;
END;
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

-- Registration is separate from conversion. The first effect and the first
-- durable mutation are fenced by the same writer transaction as the change.
CREATE TABLE zeek_cutover(
    id INTEGER PRIMARY KEY CHECK(id=1),
    binding TEXT NOT NULL CHECK(json_type(binding)='object'),
    digest TEXT NOT NULL CHECK(length(digest)=64),
    phase TEXT NOT NULL CHECK(phase IN ('prepared','verified','active','held','retired','restored')),
    first_write TEXT CHECK(json_type(first_write)='object'),
    first_effect TEXT CHECK(json_type(first_effect)='object'),
    created_at TEXT NOT NULL,
    verified_at TEXT,
    activated_at TEXT,
    closed_at TEXT
) STRICT;
CREATE TABLE zeek_cutover_history(
    sequence INTEGER PRIMARY KEY,
    phase TEXT NOT NULL,
    binding_digest TEXT NOT NULL CHECK(length(binding_digest)=64),
    occurred_at TEXT NOT NULL,
    reason TEXT NOT NULL
) STRICT;
