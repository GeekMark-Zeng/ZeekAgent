-- Original effects stay immutable. Only the digest of the admitting records,
-- not another copy of their file contents or process output, belongs here.
CREATE TABLE zeek_verification_evidence(
    ordinal INTEGER PRIMARY KEY,
    operation_id TEXT NOT NULL UNIQUE REFERENCES zeek_operations(id),
    process_id TEXT UNIQUE REFERENCES zeek_processes(id),
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL CHECK(generation>0),
    invocation_id TEXT NOT NULL REFERENCES zeek_invocations(id),
    permission_revision INTEGER NOT NULL CHECK(permission_revision>=0),
    input_revision INTEGER NOT NULL CHECK(input_revision>=0),
    record_digest TEXT NOT NULL,
    created_at TEXT NOT NULL
) STRICT;
CREATE INDEX ix_zeek_verification_evidence ON zeek_verification_evidence(run_id,generation,input_revision,ordinal);

CREATE TABLE zeek_verification_reviews(
    ordinal INTEGER PRIMARY KEY,
    id TEXT NOT NULL UNIQUE,
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL CHECK(generation>0),
    input_revision INTEGER NOT NULL CHECK(input_revision>=0),
    working_copy_id TEXT NOT NULL REFERENCES zeek_working_copies(id),
    permission_revision INTEGER NOT NULL CHECK(permission_revision>=0),
    policy_revision INTEGER NOT NULL CHECK(policy_revision>=0),
    invocation_id TEXT NOT NULL REFERENCES zeek_invocations(id),
    snapshot_id TEXT NOT NULL REFERENCES zeek_snapshots(id),
    version TEXT NOT NULL,
    evidence_version TEXT NOT NULL,
    document_digest TEXT NOT NULL,
    document_json TEXT NOT NULL CHECK(json_type(document_json)='object'),
    created_at TEXT NOT NULL,
    UNIQUE(run_id,generation,input_revision,version)
) STRICT;
CREATE INDEX ix_zeek_verification_reviews ON zeek_verification_reviews(run_id,generation,input_revision,ordinal);

CREATE TABLE zeek_verification_admissions(
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL CHECK(generation>0),
    input_revision INTEGER NOT NULL CHECK(input_revision>=0),
    action TEXT NOT NULL,
    operation_key TEXT NOT NULL,
    source_id TEXT NOT NULL REFERENCES zeek_verification_reviews(id),
    invocation_id TEXT REFERENCES zeek_invocations(id),
    created_at TEXT NOT NULL,
    PRIMARY KEY(run_id,generation,input_revision,action,operation_key)
) STRICT;

-- A request reserves exactly one boundary before crossing it. Recovery may
-- reuse a confirmed reply but never sends an unanswered request a second time.
CREATE TABLE zeek_verification_steps(
    invocation_id TEXT NOT NULL REFERENCES zeek_invocations(id),
    ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    fingerprint TEXT NOT NULL,
    claim_token TEXT,
    reply_json TEXT CHECK(json_valid(reply_json)),
    reply_digest TEXT,
    created_at TEXT NOT NULL,
    PRIMARY KEY(invocation_id,ordinal),
    CHECK((claim_token IS NULL)=(reply_json IS NOT NULL)),
    CHECK((reply_json IS NULL)=(reply_digest IS NULL))
) STRICT;

-- A user command updates the live revision without editing a frozen turn,
-- its model route, or the checkpoint digest.
CREATE TABLE zeek_policy_commands(
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL CHECK(generation>0),
    development_id TEXT NOT NULL REFERENCES zeek_developments(id),
    execution_epoch INTEGER NOT NULL,
    revision INTEGER NOT NULL CHECK(revision>0),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    PRIMARY KEY(run_id,generation,revision)
) STRICT;
