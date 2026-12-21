CREATE TABLE zeek_providers(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    root TEXT NOT NULL,
    workspace_id TEXT REFERENCES zeek_workspaces(id),
    source_key TEXT NOT NULL,
    entry_json TEXT NOT NULL CHECK(json_type(entry_json)='object'),
    activation_digest TEXT,
    deleted INTEGER NOT NULL CHECK(deleted IN (0,1)),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object')
) STRICT;
CREATE UNIQUE INDEX ix_zeek_provider_name ON zeek_providers(ifnull(workspace_id,''),source_key)
    WHERE deleted=0;
CREATE INDEX ix_zeek_providers_workspace ON zeek_providers(workspace_id,source_key)
    WHERE deleted=0;
CREATE TABLE zeek_provider_versions(
    ordinal INTEGER PRIMARY KEY AUTOINCREMENT,
    provider_id TEXT NOT NULL REFERENCES zeek_providers(id),
    version INTEGER NOT NULL,
    deleted INTEGER NOT NULL DEFAULT 0 CHECK(deleted IN (0,1)),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    UNIQUE(provider_id,version)
) STRICT;
CREATE TABLE zeek_model_discoveries(
    provider_id TEXT PRIMARY KEY REFERENCES zeek_providers(id),
    target_digest TEXT NOT NULL,
    job_ordinal INTEGER NOT NULL CHECK(job_ordinal>0),
    result_json TEXT NOT NULL CHECK(json_type(result_json)='object')
) STRICT;
CREATE TABLE zeek_credential_vault(
    id INTEGER PRIMARY KEY CHECK(id=1),
    key_id TEXT NOT NULL UNIQUE,
    initialized INTEGER NOT NULL CHECK(initialized IN (0,1))
) STRICT;
CREATE TABLE zeek_credentials(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    source TEXT NOT NULL CHECK(source IN ('env','system_keyring')),
    kind TEXT NOT NULL CHECK(kind IN ('provider_api_key','mcp_token','mcp_oauth','search_api_key','github_token')),
    scope TEXT NOT NULL CHECK(scope IN ('user','workspace')),
    workspace_id TEXT REFERENCES zeek_workspaces(id),
    env_var TEXT,
    key_id TEXT,
    format_version INTEGER NOT NULL DEFAULT 1 CHECK(format_version=1),
    ciphertext BLOB,
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    revoked_at TEXT,
    CHECK((workspace_id IS NULL)=(scope='user')),
    CHECK(revoked_at IS NOT NULL OR
        (source='env' AND env_var IS NOT NULL AND key_id IS NULL AND ciphertext IS NULL) OR
        (source='system_keyring' AND env_var IS NULL AND key_id IS NOT NULL AND ciphertext IS NOT NULL))
) STRICT;
CREATE INDEX ix_zeek_credentials_workspace ON zeek_credentials(workspace_id);
-- Preserve the old encrypted record without allowing a new physical
-- workspace to inherit its capability merely by retaining the logical ID.
CREATE TABLE zeek_detached_credentials(
    id TEXT PRIMARY KEY REFERENCES zeek_credentials(id),
    location_epoch INTEGER NOT NULL CHECK(location_epoch>0)
) STRICT;
