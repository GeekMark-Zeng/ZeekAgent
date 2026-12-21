CREATE TABLE zeek_config_resources(
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    owner TEXT NOT NULL,
    layer TEXT NOT NULL,
    name TEXT NOT NULL,
    relative_path TEXT,
    enabled_override INTEGER CHECK(enabled_override IN (0,1)),
    deleted INTEGER NOT NULL CHECK(deleted IN (0,1)),
    blocked INTEGER NOT NULL CHECK(blocked IN (0,1)),
    version INTEGER NOT NULL CHECK(version>0),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object')
) STRICT;
CREATE INDEX ix_config_resource_scope ON zeek_config_resources(kind,owner,layer,name);
CREATE TABLE zeek_resource_versions(
    ordinal INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL REFERENCES zeek_config_resources(id),
    version INTEGER NOT NULL,
    deleted INTEGER NOT NULL,
    blocked INTEGER NOT NULL,
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    UNIQUE(id,version)
) STRICT;
CREATE INDEX ix_resource_source_history ON zeek_resource_versions(id,ordinal);
CREATE TABLE zeek_imported_declarations(
    job_id TEXT PRIMARY KEY REFERENCES zeek_jobs(id) ON DELETE CASCADE,
    binding TEXT NOT NULL,
    counts TEXT NOT NULL CHECK(json_type(counts)='object')
) STRICT;
