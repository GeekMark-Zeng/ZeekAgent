-- A designation is granted by the local user in a single original input.
-- An unmatched, ambiguous, withdrawn or restored designation cannot confer
-- any new access. An edge is bound only after both endpoints are resolved.
CREATE TABLE zeek_hyper_file_rules(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),
    input_id TEXT NOT NULL REFERENCES zeek_hyper_inputs(id),
    ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    producer_workspace_id TEXT NOT NULL,
    recipient_workspace_id TEXT NOT NULL,
    producer_epoch INTEGER,
    recipient_epoch INTEGER,
    path TEXT NOT NULL,
    required_result TEXT,
    status TEXT NOT NULL CHECK(status IN('active','revoked','review_required','superseded')),
    origin_epoch TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    UNIQUE(input_id,ordinal),
    CHECK(producer_workspace_id<>recipient_workspace_id)
) STRICT;
CREATE INDEX ix_native_file_rule ON zeek_hyper_file_rules(objective_id,status,input_id);

CREATE TABLE zeek_hyper_file_edges(
    rule_id TEXT NOT NULL REFERENCES zeek_hyper_file_rules(id),
    edge_id TEXT NOT NULL REFERENCES zeek_hyper_dependencies(id),
    resolved INTEGER NOT NULL CHECK(resolved IN(0,1)),
    PRIMARY KEY(rule_id,edge_id)
) STRICT;
CREATE INDEX ix_native_rule_edge ON zeek_hyper_file_edges(edge_id);

-- A grant points at a committed immutable output. No path is ever joined to
-- the producer's live directory or made writable by the recipient.
CREATE TABLE zeek_hyper_file_grants(
    id TEXT PRIMARY KEY,
    rule_id TEXT NOT NULL REFERENCES zeek_hyper_file_rules(id),
    rule_version INTEGER NOT NULL,
    edge_id TEXT NOT NULL REFERENCES zeek_hyper_dependencies(id),
    publication_id TEXT NOT NULL UNIQUE,
    publication_version INTEGER NOT NULL,
    producer_item_id TEXT NOT NULL REFERENCES zeek_hyper_work_items(id),
    recipient_item_id TEXT NOT NULL REFERENCES zeek_hyper_work_items(id),
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL,
    path TEXT NOT NULL,
    digest TEXT NOT NULL,
    byte_length INTEGER NOT NULL CHECK(byte_length>=0),
    artifact_id TEXT NOT NULL REFERENCES zeek_artifacts(id),
    snapshot_id TEXT NOT NULL REFERENCES zeek_snapshots(id),
    operation_id TEXT NOT NULL REFERENCES zeek_operations(id),
    status TEXT NOT NULL CHECK(status IN('active','revoked','superseded','review_required')),
    grant_json TEXT NOT NULL CHECK(json_type(grant_json)='object'),
    grant_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(rule_id,edge_id,publication_version)
) STRICT;
CREATE UNIQUE INDEX ix_native_file_active ON zeek_hyper_file_grants(edge_id) WHERE status='active';
CREATE INDEX ix_native_file_recipient ON zeek_hyper_file_grants(recipient_item_id,status);
CREATE INDEX ix_native_file_producer ON zeek_hyper_file_grants(producer_item_id,status);
CREATE INDEX ix_native_file_run ON zeek_hyper_file_grants(run_id);

CREATE TABLE zeek_hyper_file_ancestors(
    grant_id TEXT NOT NULL REFERENCES zeek_hyper_file_grants(id),
    source_id TEXT NOT NULL REFERENCES zeek_hyper_file_grants(id),
    digest TEXT NOT NULL,
    PRIMARY KEY(grant_id,source_id),
    CHECK(grant_id<>source_id)
) STRICT;
CREATE INDEX ix_native_ancestor ON zeek_hyper_file_ancestors(source_id);

CREATE TABLE zeek_hyper_handoff_reads(
    id TEXT PRIMARY KEY,
    grant_id TEXT NOT NULL REFERENCES zeek_hyper_file_grants(id),
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    turn_id TEXT NOT NULL REFERENCES zeek_turns(id),
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL,
    invocation_id TEXT NOT NULL REFERENCES zeek_invocations(id),
    permission_revision INTEGER NOT NULL,
    context_epoch INTEGER NOT NULL,
    grant_digest TEXT NOT NULL,
    ranges TEXT NOT NULL CHECK(json_type(ranges)='array'),
    complete INTEGER NOT NULL CHECK(complete IN(0,1)),
    created_at TEXT NOT NULL,
    UNIQUE(run_id,generation,grant_id)
) STRICT;
CREATE INDEX ix_native_handoff_read_session ON zeek_hyper_handoff_reads(session_id,context_epoch);
CREATE INDEX ix_native_handoff_read_grant ON zeek_hyper_handoff_reads(grant_id);
CREATE INDEX ix_native_handoff_turn ON zeek_hyper_handoff_reads(turn_id);
-- Non-transferable legacy read receipts forbid carrying imported bytes
-- into a new model context. No access token is recreated by migration.
CREATE TABLE zeek_hyper_retained_reads(
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    turn_id TEXT NOT NULL,
    context_epoch INTEGER NOT NULL,
    PRIMARY KEY(session_id,context_epoch,turn_id)
) STRICT;
CREATE INDEX ix_native_imported_read_turn ON zeek_hyper_retained_reads(turn_id);
CREATE TABLE zeek_hyper_joint_attempts(
    ordinal INTEGER PRIMARY KEY,
    task_id TEXT NOT NULL REFERENCES zeek_hyper_work_items(id),
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    operation_id TEXT NOT NULL REFERENCES zeek_operations(id),
    grant_id TEXT NOT NULL REFERENCES zeek_hyper_file_grants(id),
    receipt_id TEXT NOT NULL REFERENCES zeek_hyper_handoff_reads(id),
    requirement_id TEXT NOT NULL REFERENCES zeek_hyper_requirements(id),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    digest TEXT NOT NULL,
    UNIQUE(operation_id,requirement_id)
) STRICT;
CREATE INDEX ix_native_joint_attempts ON zeek_hyper_joint_attempts(task_id,ordinal DESC);

CREATE TABLE zeek_hyper_report_reviews(
    id TEXT PRIMARY KEY,
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_objectives(id),
    input_id TEXT UNIQUE REFERENCES zeek_hyper_inputs(id),
    job_id TEXT UNIQUE REFERENCES zeek_jobs(id),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    digest TEXT NOT NULL
) STRICT;
CREATE INDEX ix_native_report_reviews ON zeek_hyper_report_reviews(objective_id,input_id);

CREATE TABLE zeek_hyper_restore_reviews(
    objective_id TEXT PRIMARY KEY REFERENCES zeek_hyper_objectives(id),
    restore_id TEXT NOT NULL,
    header_json TEXT NOT NULL CHECK(json_type(header_json)='object'),
    digest TEXT NOT NULL
) STRICT;
CREATE TABLE zeek_hyper_restore_tasks(
    objective_id TEXT NOT NULL REFERENCES zeek_hyper_restore_reviews(objective_id),
    task_id TEXT NOT NULL,
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    PRIMARY KEY(objective_id,task_id)
) STRICT;
CREATE TABLE zeek_hyper_restore_files(
    objective_id TEXT NOT NULL,
    task_id TEXT NOT NULL,
    file_id TEXT NOT NULL,
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    PRIMARY KEY(objective_id,task_id,file_id),
    FOREIGN KEY(objective_id,task_id) REFERENCES zeek_hyper_restore_tasks(objective_id,task_id)
) STRICT;
