-- The owner and logical identity remain stable across worker replacement.
CREATE TABLE zeek_operations(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    owner_key TEXT NOT NULL,
    logical_key TEXT NOT NULL CHECK(length(logical_key) BETWEEN 1 AND 1024),
    run_id TEXT REFERENCES zeek_runs(id),
    job_id TEXT REFERENCES zeek_jobs(id),
    generation INTEGER CHECK(generation>0),
    status TEXT NOT NULL CHECK(status IN ('not_started','running','succeeded','failed','unknown')),
    claim_token TEXT,
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
    UNIQUE(owner_key,logical_key),
    CHECK((job_id IS NULL AND generation IS NOT NULL) OR (run_id IS NULL AND generation IS NULL)),
    CHECK((job_id IS NOT NULL AND owner_key='job:'||job_id) OR
          (job_id IS NULL AND run_id IS NOT NULL AND owner_key='run:'||run_id)),
    CHECK((status='running')=(claim_token IS NOT NULL))
) STRICT;
CREATE INDEX ix_zeek_run_effects ON zeek_operations(run_id,status,created_at,id);
CREATE INDEX ix_zeek_job_effects ON zeek_operations(job_id,status,created_at,id);
CREATE TABLE zeek_operation_resolutions(
    id TEXT PRIMARY KEY,
    operation_id TEXT NOT NULL REFERENCES zeek_operations(id),
    request_json TEXT NOT NULL CHECK(json_valid(request_json))
) STRICT;
CREATE INDEX ix_operation_resolutions ON zeek_operation_resolutions(operation_id);
CREATE TABLE zeek_retention_pins(
    target_kind TEXT NOT NULL,
    target_id TEXT NOT NULL,
    owner_kind TEXT NOT NULL,
    owner_id TEXT NOT NULL,
    reason TEXT NOT NULL,
    PRIMARY KEY(target_kind,target_id,owner_kind,owner_id)
) STRICT;
CREATE INDEX ix_zeek_evidence_owner ON zeek_retention_pins(owner_kind,owner_id,reason,target_id);

CREATE TABLE zeek_processes(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    run_id TEXT REFERENCES zeek_runs(id),
    job_id TEXT REFERENCES zeek_jobs(id),
    working_copy_id TEXT REFERENCES zeek_working_copies(id),
    operation_id TEXT NOT NULL UNIQUE REFERENCES zeek_operations(id),
    status TEXT NOT NULL CHECK(status IN ('starting','running','stopping','exited','failed','recovery_required')),
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json))
) STRICT;
CREATE INDEX ix_zeek_live_processes ON zeek_processes(run_id,status,operation_id);
CREATE INDEX ix_zeek_live_job_processes ON zeek_processes(job_id,status,operation_id);

CREATE TABLE zeek_approvals(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    operation_id TEXT NOT NULL REFERENCES zeek_operations(id),
    request_version INTEGER NOT NULL CHECK(request_version>0),
    run_id TEXT REFERENCES zeek_runs(id),
    job_id TEXT REFERENCES zeek_jobs(id),
    status TEXT NOT NULL CHECK(status IN ('pending','approved','rejected','superseded','expired')),
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json)),
    decision_json TEXT CHECK(json_valid(decision_json)),
    UNIQUE(operation_id,request_version)
) STRICT;
CREATE INDEX ix_zeek_run_approvals ON zeek_approvals(run_id,status,id);
CREATE INDEX ix_zeek_job_approvals ON zeek_approvals(job_id,status,id);
CREATE UNIQUE INDEX ix_active_approval ON zeek_approvals(operation_id) WHERE status='pending';
CREATE TABLE zeek_grants(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    scope TEXT NOT NULL CHECK(scope IN ('session','workspace','user')),
    scope_id TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    source_grant_id TEXT REFERENCES zeek_grants(id),
    snapshot_json TEXT NOT NULL CHECK(json_valid(snapshot_json))
) STRICT;
CREATE INDEX ix_grant_scope ON zeek_grants(scope,scope_id,fingerprint);
