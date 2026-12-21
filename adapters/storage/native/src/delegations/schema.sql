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

-- A check is tied to one immutable closed input, never to the text of a
-- tool response. The report cannot be transferred to the run-wide ledger.
CREATE TABLE zeek_module_reviews(
    invocation_id TEXT PRIMARY KEY REFERENCES zeek_invocations(id),
    parent_id TEXT NOT NULL REFERENCES zeek_invocations(id),
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL,
    development_id TEXT NOT NULL REFERENCES zeek_developments(id),
    working_copy_id TEXT NOT NULL REFERENCES zeek_working_copies(id),
    candidate_id TEXT REFERENCES zeek_delegations(id),
    permission_revision INTEGER NOT NULL,
    input_revision INTEGER NOT NULL,
    policy_digest TEXT NOT NULL,
    scope_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    attempt INTEGER NOT NULL CHECK(attempt>0),
    status TEXT NOT NULL CHECK(status IN('queued','passed','failed','blocked','stale')),
    inputs_json TEXT NOT NULL CHECK(json_type(inputs_json)='object'),
    result_json TEXT CHECK(json_type(result_json)='object'),
    result_digest TEXT,
    UNIQUE(run_id,generation,scope_id,fingerprint,attempt)
) STRICT;
CREATE INDEX ix_module_review_run ON zeek_module_reviews(run_id,generation,status);
CREATE TABLE zeek_module_seals(
    run_id TEXT PRIMARY KEY REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL,
    development_id TEXT NOT NULL REFERENCES zeek_developments(id),
    working_copy_id TEXT NOT NULL REFERENCES zeek_working_copies(id),
    snapshot_id TEXT NOT NULL REFERENCES zeek_snapshots(id),
    permission_revision INTEGER NOT NULL,
    input_revision INTEGER NOT NULL,
    policy_digest TEXT NOT NULL,
    change_revision TEXT NOT NULL,
    state_digest TEXT NOT NULL
) STRICT;

CREATE TABLE zeek_module_evidence(
    ordinal INTEGER PRIMARY KEY,
    operation_id TEXT NOT NULL UNIQUE REFERENCES zeek_operations(id),
    invocation_id TEXT NOT NULL REFERENCES zeek_module_reviews(invocation_id),
    record_digest TEXT NOT NULL
) STRICT;
CREATE INDEX ix_module_evidence_actor ON zeek_module_evidence(invocation_id,ordinal);
