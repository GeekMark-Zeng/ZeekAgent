-- Registration before the first request keeps a disconnected send
-- replayable without allowing an unknown model operation to repeat.
CREATE TABLE zeek_development_routes(
    id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    capture_digest TEXT NOT NULL,
    command_digest TEXT NOT NULL,
    body_digest TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('pending','ready','failed','consumed')),
    decision TEXT,
    created_at TEXT NOT NULL,
    CHECK((status IN ('consumed','ready'))=(decision IS NOT NULL))
) STRICT;
CREATE INDEX ix_development_routes ON zeek_development_routes(session_id,capture_digest,status);
CREATE UNIQUE INDEX ix_issued_routes ON zeek_development_routes(command_digest) WHERE status<>'failed';

CREATE TABLE zeek_direct_requests(
    summary_id TEXT REFERENCES zeek_context_previews(id) ON DELETE CASCADE,
    route_id TEXT REFERENCES zeek_development_routes(id) ON DELETE CASCADE,
    owner_id TEXT AS (coalesce(summary_id,route_id)) VIRTUAL,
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
    CHECK((summary_id IS NULL)<>(route_id IS NULL)),
    PRIMARY KEY(operation_id,ordinal)
) STRICT;
CREATE INDEX ix_direct_requests ON zeek_direct_requests(owner_id);
CREATE INDEX ix_direct_summary ON zeek_direct_requests(summary_id) WHERE summary_id IS NOT NULL;
CREATE INDEX ix_direct_route ON zeek_direct_requests(route_id) WHERE route_id IS NOT NULL;

-- A restriction carries no provider credential, live permission or model grant.
-- It survives deletion of the originating run while an exact fork still uses
-- the source. Deleting the last message link drops the associated restriction.
CREATE TABLE zeek_history_route_fences(
    session_id TEXT NOT NULL,
    message_id TEXT NOT NULL,
    context_epoch INTEGER NOT NULL CHECK(context_epoch>=0),
    source_version INTEGER NOT NULL CHECK(source_version>0),
    workspace_identity TEXT NOT NULL,
    destinations TEXT NOT NULL CHECK(json_type(destinations)='object'),
    require_handoff INTEGER NOT NULL CHECK(require_handoff IN(0,1)),
    PRIMARY KEY(session_id,message_id,destinations),
    FOREIGN KEY(session_id,message_id) REFERENCES zeek_session_messages(session_id,message_id) ON DELETE CASCADE
) STRICT;
CREATE INDEX ix_history_routes ON zeek_history_route_fences(session_id,context_epoch);
