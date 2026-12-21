CREATE TABLE zeek_mcp_authorizations(
    id TEXT PRIMARY KEY,
    server_id TEXT NOT NULL REFERENCES zeek_config_resources(id),
    scope_id TEXT,
    session_id TEXT,
    session_revision INTEGER,
    callback TEXT NOT NULL,
    state_digest TEXT NOT NULL UNIQUE,
    connection_digest TEXT NOT NULL,
    phase TEXT NOT NULL CHECK(phase IN ('preparing','pending','exchanging','authorized','denied','failed','expired')),
    expires_at TEXT NOT NULL,
    verifier BLOB,
    route_json TEXT CHECK(json_type(route_json)='object'),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object')
) STRICT;
CREATE UNIQUE INDEX ix_mcp_one_auth ON zeek_mcp_authorizations(server_id)
    WHERE phase IN ('preparing','pending','exchanging');
CREATE INDEX ix_mcp_authorization_state ON zeek_mcp_authorizations(callback,phase,state_digest);

CREATE TABLE zeek_mcp_grants(
    server_id TEXT PRIMARY KEY REFERENCES zeek_config_resources(id),
    credential_id TEXT NOT NULL UNIQUE REFERENCES zeek_credentials(id),
    authorization_id TEXT NOT NULL REFERENCES zeek_mcp_authorizations(id),
    connection_digest TEXT NOT NULL,
    token_revision INTEGER NOT NULL CHECK(token_revision>0),
    expires_at TEXT,
    refresh TEXT
) STRICT;
