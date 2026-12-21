CREATE TABLE zeek_installation_plans(
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL CHECK(kind IN ('skill','plugin')),
    owner TEXT NOT NULL,
    target TEXT NOT NULL,
    status TEXT NOT NULL,
    job_id TEXT UNIQUE REFERENCES zeek_jobs(id),
    version INTEGER NOT NULL CHECK(version>0),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    payload_json TEXT NOT NULL CHECK(json_type(payload_json)='object')
) STRICT;
CREATE UNIQUE INDEX ix_installation_claim ON zeek_installation_plans(owner,kind,target)
    WHERE status='executing';
-- The marker is committed before an atomic directory transfer. Only the
-- original directory identity and manifest may resolve an interrupted move.
CREATE TABLE zeek_installation_publications(
    id TEXT PRIMARY KEY REFERENCES zeek_installation_plans(id),
    owner TEXT NOT NULL,
    target TEXT NOT NULL,
    stage_path TEXT NOT NULL,
    identity TEXT NOT NULL CHECK(json_valid(identity)),
    digest TEXT NOT NULL,
    environment TEXT CHECK(json_type(environment)='object'),
    UNIQUE(owner,target)
) STRICT;
CREATE TABLE zeek_plugins(
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    plan_id TEXT,
    version INTEGER NOT NULL CHECK(version>0),
    deleted INTEGER NOT NULL CHECK(deleted IN (0,1)),
    blocked INTEGER NOT NULL CHECK(blocked IN (0,1)),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    identity TEXT NOT NULL CHECK(json_valid(identity)),
    executable_paths TEXT NOT NULL CHECK(json_type(executable_paths)='array')
) STRICT;
CREATE UNIQUE INDEX ix_installed_plugin ON zeek_plugins(owner,name) WHERE deleted=0;
CREATE TABLE zeek_plugin_parts(
    id TEXT PRIMARY KEY,
    plugin_id TEXT NOT NULL REFERENCES zeek_plugins(id),
    kind TEXT NOT NULL,
    enabled INTEGER NOT NULL CHECK(enabled IN (0,1))
) STRICT;
CREATE INDEX ix_installed_components ON zeek_plugin_parts(plugin_id);
CREATE TRIGGER zeek_plugin_add AFTER INSERT ON zeek_plugins BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('plugin',NEW.id,NEW.owner,'',NEW.name,0,NEW.deleted,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_plugin_change AFTER UPDATE OF version ON zeek_plugins BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('plugin',NEW.id,NEW.owner,'',NEW.name,0,NEW.deleted,NEW.snapshot_json);
END;
