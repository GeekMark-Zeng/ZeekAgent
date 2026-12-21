CREATE TABLE zeek_mcp_tools(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    server_id TEXT NOT NULL REFERENCES zeek_config_resources(id),
    server_version INTEGER NOT NULL CHECK(server_version>0),
    name TEXT NOT NULL,
    deleted INTEGER NOT NULL CHECK(deleted IN (0,1)),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    UNIQUE(server_id,name)
) STRICT;

CREATE TABLE zeek_mcp_connections(
    id TEXT PRIMARY KEY,
    version INTEGER NOT NULL CHECK(version>0),
    server_id TEXT NOT NULL REFERENCES zeek_config_resources(id),
    server_version INTEGER NOT NULL CHECK(server_version>0),
    session_id TEXT NOT NULL REFERENCES zeek_sessions(id),
    status TEXT NOT NULL,
    job_id TEXT,
    catalog_digest TEXT,
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    UNIQUE(server_id,session_id)
) STRICT;
CREATE INDEX ix_mcp_session ON zeek_mcp_connections(session_id,status);

-- Connection processes remain session-owned after the connect job settles.
-- The broker gets no execution time before its suspended identity is saved.
CREATE TABLE zeek_mcp_launches(
    operation_id TEXT PRIMARY KEY REFERENCES zeek_operations(id),
    connection_id TEXT NOT NULL REFERENCES zeek_mcp_connections(id),
    job_id TEXT NOT NULL UNIQUE REFERENCES zeek_jobs(id),
    launched_at TEXT NOT NULL,
    identity_json TEXT NOT NULL CHECK(json_type(identity_json)='object')
) STRICT;

CREATE TRIGGER zeek_mcp_connection_insert AFTER INSERT ON zeek_mcp_connections BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('mcp_connection',NEW.id,NEW.server_id,NEW.session_id,NEW.id,0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_mcp_connection_update AFTER UPDATE OF version ON zeek_mcp_connections BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('mcp_connection',NEW.id,NEW.server_id,NEW.session_id,NEW.id,0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_mcp_tool_insert AFTER INSERT ON zeek_mcp_tools BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('mcp_tool',NEW.id,NEW.server_id,cast(NEW.server_version AS TEXT),NEW.name,0,NEW.deleted,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_mcp_tool_update AFTER UPDATE OF version ON zeek_mcp_tools BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('mcp_tool',NEW.id,NEW.server_id,cast(NEW.server_version AS TEXT),NEW.name,0,NEW.deleted,NEW.snapshot_json);
END;
