CREATE TABLE zeek_workspace_purpose_claims (
    report_id TEXT PRIMARY KEY REFERENCES zeek_hyper_workspace_reports(id),
    workspace_id TEXT NOT NULL REFERENCES zeek_workspaces(id),
    location_epoch INTEGER NOT NULL,
    purpose_revision INTEGER NOT NULL,
    suggestion_id TEXT NOT NULL,
    fact_digest TEXT NOT NULL,
    description TEXT NOT NULL
) STRICT;
CREATE INDEX ix_workspace_purpose_scope
ON zeek_workspace_purpose_claims(workspace_id,location_epoch,purpose_revision,suggestion_id);
CREATE TABLE zeek_workspace_purpose_decisions (
    suggestion_id TEXT PRIMARY KEY,
    workspace_id TEXT NOT NULL REFERENCES zeek_workspaces(id),
    source_id TEXT NOT NULL REFERENCES zeek_workspace_purpose_claims(report_id),
    source_version INTEGER NOT NULL,
    source_digest TEXT NOT NULL,
    request_epoch TEXT NOT NULL,
    request_version INTEGER NOT NULL,
    decision TEXT NOT NULL CHECK(decision IN('accept','ignore')),
    workspace_version INTEGER NOT NULL,
    applied_revision INTEGER,
    decided_at TEXT NOT NULL
) STRICT;
CREATE TABLE zeek_workspace_profile_checks (
    workspace_id TEXT PRIMARY KEY REFERENCES zeek_workspaces(id),
    location_epoch INTEGER NOT NULL,
    checked_at TEXT,
    checked_revision INTEGER,
    checked_state TEXT,
    checked_source_id TEXT
) STRICT;
