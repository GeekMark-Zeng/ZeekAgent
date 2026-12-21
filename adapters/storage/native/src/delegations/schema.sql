CREATE TABLE zeek_task_constraints(
    scope_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object')
) STRICT;
CREATE INDEX ix_task_constraint_session ON zeek_task_constraints(session_id);

-- Admission identity is stable across continuation. The active scope and
-- worker fence are renewed separately and are never part of the public text.
CREATE TABLE zeek_delegations(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    development_id TEXT NOT NULL REFERENCES zeek_developments(id),
    original_run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    logical_key TEXT NOT NULL,
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL CHECK(generation>0),
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    workspace_id TEXT REFERENCES zeek_workspaces(id),
    working_copy_id TEXT REFERENCES zeek_working_copies(id),
    parent_id TEXT REFERENCES zeek_invocations(id),
    invocation_id TEXT UNIQUE REFERENCES zeek_invocations(id),
    revision INTEGER NOT NULL CHECK(revision>0),
    status TEXT NOT NULL CHECK(status IN (
        'queued','running','blocked','succeeded','accepted','failed','cancelling','cancelled','unknown')),
    deferrals INTEGER NOT NULL DEFAULT 0 CHECK(deferrals>=0),
    permission_revision INTEGER NOT NULL,
    admitted_digest TEXT NOT NULL,
    mandate_json TEXT CHECK(mandate_json IS NULL OR json_type(mandate_json)='object'),
    lease_token TEXT,
    lease_epoch INTEGER NOT NULL DEFAULT 0,
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    context_json TEXT CHECK(context_json IS NULL OR json_type(context_json)='object'),
    UNIQUE(development_id,original_run_id,logical_key)
) STRICT;
CREATE INDEX ix_delegations_development ON zeek_delegations(development_id,ordinal);
CREATE INDEX ix_delegations_run ON zeek_delegations(run_id,generation,status);
CREATE INDEX ix_delegations_workspace ON zeek_delegations(workspace_id,status);
CREATE TABLE zeek_delegation_events(
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    development_id TEXT NOT NULL,
    task_id TEXT NOT NULL REFERENCES zeek_delegations(id),
    payload_json TEXT NOT NULL CHECK(json_type(payload_json)='object')
) STRICT;
CREATE INDEX ix_delegation_events_development ON zeek_delegation_events(development_id,sequence);
CREATE TABLE zeek_delegation_messages(
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    task_id TEXT NOT NULL REFERENCES zeek_delegations(id),
    logical_key TEXT NOT NULL,
    payload_json TEXT NOT NULL CHECK(json_type(payload_json)='object'),
    UNIQUE(task_id,logical_key)
) STRICT;
CREATE INDEX ix_delegation_messages_pending ON zeek_delegation_messages(task_id,sequence);
CREATE TABLE zeek_delegation_receipts(
    task_id TEXT PRIMARY KEY REFERENCES zeek_delegations(id),
    cursor INTEGER NOT NULL CHECK(cursor>=0)
) STRICT;

CREATE TABLE zeek_candidate_inputs(
    snapshot_id TEXT PRIMARY KEY REFERENCES zeek_snapshots(id) ON DELETE CASCADE,
    task_id TEXT NOT NULL REFERENCES zeek_delegations(id)
) STRICT;

CREATE TABLE zeek_candidate_publications(
    task_id TEXT NOT NULL REFERENCES zeek_delegations(id),
    revision INTEGER NOT NULL CHECK(revision>0),
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL,
    parent_id TEXT NOT NULL REFERENCES zeek_invocations(id),
    token TEXT NOT NULL,
    path TEXT NOT NULL,
    before_digest TEXT,
    after_digest TEXT,
    logical_key TEXT NOT NULL,
    operation_id TEXT UNIQUE REFERENCES zeek_operations(id),
    PRIMARY KEY(task_id,revision,path),
    UNIQUE(run_id,logical_key)
) STRICT;
CREATE INDEX ix_candidate_scope ON zeek_candidate_publications(run_id,generation,parent_id,path);
CREATE TABLE zeek_delegation_commands(
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL,
    actor TEXT NOT NULL REFERENCES zeek_invocations(id),
    logical_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    response_json TEXT NOT NULL CHECK(json_type(response_json)='object'),
    PRIMARY KEY(run_id,generation,actor,logical_key)
) STRICT;
