-- Independent manual requests own their own receipts. They are not a model
-- turn and cannot grant a run, tool, approval or verification outcome.
CREATE TABLE zeek_context_previews(
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    context_epoch INTEGER NOT NULL CHECK(context_epoch>=0),
    context_version INTEGER NOT NULL CHECK(context_version>0),
    command_digest TEXT NOT NULL UNIQUE,
    body_digest TEXT NOT NULL,
    capture_digest TEXT NOT NULL,
    created_at TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','failed','published','applied')),
    artifact_id TEXT UNIQUE REFERENCES zeek_artifacts(id),
    preview_json TEXT CHECK(json_type(preview_json)='object'),
    applied_json TEXT CHECK(json_type(applied_json)='object'),
    CHECK((status IN ('published','applied'))=(artifact_id IS NOT NULL AND preview_json IS NOT NULL)),
    CHECK((status='applied')=(applied_json IS NOT NULL))
) STRICT;
CREATE INDEX ix_context_preview_session ON zeek_context_previews(session_id);
CREATE TABLE zeek_context_preview_requests(
    preview_id TEXT NOT NULL REFERENCES zeek_context_previews(id) ON DELETE CASCADE,
    operation_id TEXT NOT NULL,
    ordinal INTEGER NOT NULL CHECK(ordinal>=0),
    provider_id TEXT NOT NULL,
    provider_version INTEGER NOT NULL CHECK(provider_version>0),
    credential_revision INTEGER NOT NULL CHECK(credential_revision>=0),
    request_digest TEXT NOT NULL,
    method TEXT NOT NULL CHECK(method IN ('GET','POST')),
    admitted_at TEXT NOT NULL,
    receipt_json TEXT CHECK(json_type(receipt_json)='object'),
    usage_json TEXT CHECK(json_type(usage_json)='object'),
    PRIMARY KEY(operation_id,ordinal)
) STRICT;
CREATE INDEX ix_context_preview_calls ON zeek_context_preview_requests(preview_id);

CREATE TABLE zeek_context_reuse(
    context_id TEXT PRIMARY KEY REFERENCES zeek_contexts(id) ON DELETE CASCADE,
    digest TEXT NOT NULL
) STRICT;
