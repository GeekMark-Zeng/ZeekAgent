-- One logical exchange can comprise several admitted requests (including polls).
-- No request body, secret, proxy address or provider completion is saved here.
CREATE TABLE zeek_model_requests(
    operation_id TEXT NOT NULL REFERENCES zeek_operations(id),
    ordinal INTEGER NOT NULL CHECK(ordinal >= 0),
    provider_id TEXT NOT NULL,
    provider_version INTEGER NOT NULL CHECK(provider_version>0),
    request_digest TEXT NOT NULL,
    credential_revision INTEGER NOT NULL CHECK(credential_revision>=0),
    purpose TEXT NOT NULL CHECK(purpose IN ('inference','discovery','embedding')),
    method TEXT NOT NULL CHECK(method IN ('POST','GET')),
    admitted_at TEXT NOT NULL,
    receipt_json TEXT CHECK(json_type(receipt_json)='object'),
    PRIMARY KEY(operation_id,ordinal)
) STRICT;

CREATE TABLE zeek_provider_continuations(
    attempt_id TEXT PRIMARY KEY REFERENCES zeek_attempts(id),
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    operation_id TEXT NOT NULL UNIQUE REFERENCES zeek_operations(id),
    generation INTEGER NOT NULL CHECK(generation>0),
    sealed BLOB NOT NULL
) STRICT;
