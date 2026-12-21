CREATE TABLE zeek_workflows(
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    path TEXT NOT NULL,
    document_id TEXT NOT NULL,
    document_json TEXT NOT NULL CHECK(json_type(document_json)='object'),
    source_digest TEXT NOT NULL,
    revision INTEGER NOT NULL CHECK(revision>0),
    plugin_id TEXT,
    plugin_active INTEGER NOT NULL DEFAULT 1 CHECK(plugin_active IN(0,1)),
    enabled_override INTEGER NOT NULL CHECK(enabled_override IN(0,1)),
    deleted INTEGER NOT NULL DEFAULT 0 CHECK(deleted IN(0,1)),
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    UNIQUE(owner,document_id)
) STRICT;
CREATE UNIQUE INDEX ix_workflow_paths ON zeek_workflows(owner,path COLLATE NOCASE) WHERE deleted=0;
CREATE TRIGGER zeek_workflow_created AFTER INSERT ON zeek_workflows BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,position,archived,deleted,body)
        VALUES('workflow',NEW.id,NEW.owner,NEW.document_id,0,NEW.deleted,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_workflow_changed AFTER UPDATE ON zeek_workflows BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,position,archived,deleted,body)
        VALUES('workflow',NEW.id,NEW.owner,NEW.document_id,0,NEW.deleted,NEW.snapshot_json);
END;
CREATE TABLE zeek_workflow_versions(
    ordinal INTEGER PRIMARY KEY AUTOINCREMENT,
    id TEXT NOT NULL UNIQUE,
    workflow_id TEXT NOT NULL REFERENCES zeek_workflows(id),
    version INTEGER NOT NULL,
    document_digest TEXT NOT NULL,
    graph_digest TEXT NOT NULL,
    snapshot_json TEXT NOT NULL CHECK(json_type(snapshot_json)='object'),
    dependency_json TEXT NOT NULL CHECK(json_type(dependency_json)='object'),
    native_digest TEXT,
    UNIQUE(workflow_id,version)
) STRICT;
CREATE TABLE zeek_workflow_uses(
    version_id TEXT NOT NULL REFERENCES zeek_workflow_versions(id),
    kind TEXT NOT NULL,
    resource_id TEXT NOT NULL,
    PRIMARY KEY(version_id,kind,resource_id)
) STRICT;
CREATE TRIGGER zeek_workflow_version_created AFTER INSERT ON zeek_workflow_versions BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,position,archived,deleted,body)
        VALUES('workflow_version',NEW.id,NEW.workflow_id,printf('%020d',NEW.version),0,0,NEW.snapshot_json);
END;
CREATE INDEX ix_workflow_uses ON zeek_workflow_uses(kind,resource_id);
CREATE TABLE zeek_workflow_runs(
    run_id TEXT PRIMARY KEY REFERENCES zeek_runs(id),
    version_id TEXT NOT NULL REFERENCES zeek_workflow_versions(id),
    generation INTEGER NOT NULL,
    revision INTEGER NOT NULL,
    control_json TEXT NOT NULL CHECK(json_type(control_json)='object'),
    inline_seal TEXT,
    single_step INTEGER NOT NULL DEFAULT 0 CHECK(single_step IN(0,1)),
    breakpoint_version INTEGER NOT NULL DEFAULT 1,
    breakpoints_json TEXT NOT NULL DEFAULT '[]' CHECK(json_type(breakpoints_json)='array')
) STRICT;
CREATE INDEX ix_workflow_run_version ON zeek_workflow_runs(version_id,run_id);
CREATE TABLE zeek_workflow_receipts(
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL,
    actor_key TEXT NOT NULL,
    parent_id TEXT NOT NULL REFERENCES zeek_invocations(id),
    invocation_id TEXT NOT NULL UNIQUE REFERENCES zeek_invocations(id),
    request_digest TEXT NOT NULL,
    result_json TEXT NOT NULL CHECK(json_type(result_json)='object'),
    receipt_seal TEXT NOT NULL,
    PRIMARY KEY(run_id,generation,actor_key)
) STRICT;
CREATE TABLE zeek_workflow_nodes(
    invocation_id TEXT PRIMARY KEY REFERENCES zeek_invocations(id),
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL,
    version_id TEXT NOT NULL REFERENCES zeek_workflow_versions(id),
    actor_key TEXT NOT NULL,
    node_id TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    resolution_json TEXT CHECK(resolution_json IS NULL OR json_type(resolution_json)='object'),
    UNIQUE(run_id,generation,actor_key)
) STRICT;
CREATE INDEX ix_workflow_node_run ON zeek_workflow_nodes(run_id,generation);
CREATE TABLE zeek_workflow_edits(
    run_id TEXT NOT NULL REFERENCES zeek_runs(id),
    generation INTEGER NOT NULL,
    reference TEXT NOT NULL,
    revision INTEGER NOT NULL,
    request_digest TEXT NOT NULL,
    state_json TEXT NOT NULL CHECK(json_type(state_json)='object'),
    PRIMARY KEY(run_id,generation,reference,revision)
) STRICT;
