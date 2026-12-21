-- Freeze mutable catalog entries when a resource changes, never while the
-- sidebar pages through history. Older versions live for the cursor lifetime.
CREATE TABLE zeek_catalog_safety(
    singleton INTEGER PRIMARY KEY CHECK(singleton=1),
    invalidation INTEGER NOT NULL
) STRICT;
INSERT INTO zeek_catalog_safety VALUES(1,0);
CREATE TABLE zeek_catalog_versions(
    revision INTEGER PRIMARY KEY AUTOINCREMENT,
    kind TEXT NOT NULL,
    id TEXT NOT NULL,
    owner TEXT,
    relation TEXT,
    position TEXT NOT NULL,
    archived INTEGER NOT NULL,
    deleted INTEGER NOT NULL,
    body TEXT NOT NULL CHECK(json_valid(body)),
    superseded INTEGER,
    prune_after INTEGER
) STRICT;
CREATE INDEX ix_catalog_prune ON zeek_catalog_versions(prune_after) WHERE prune_after IS NOT NULL;
CREATE INDEX ix_catalog_versions ON zeek_catalog_versions(kind,id,revision);
CREATE INDEX ix_catalog_seek ON zeek_catalog_versions(kind,position,id);
CREATE INDEX ix_catalog_owner ON zeek_catalog_versions(kind,owner,position,id);
CREATE INDEX ix_catalog_relation ON zeek_catalog_versions(kind,relation,position,id);

CREATE TRIGGER zeek_catalog_retire AFTER INSERT ON zeek_catalog_versions BEGIN
    UPDATE zeek_catalog_versions SET superseded=NEW.revision,prune_after=unixepoch()+901
    WHERE kind=NEW.kind AND id=NEW.id AND revision<NEW.revision AND superseded IS NULL;
    DELETE FROM zeek_catalog_versions WHERE revision IN (
        SELECT revision FROM zeek_catalog_versions WHERE prune_after<=unixepoch()
        ORDER BY prune_after LIMIT 32
    );
END;

-- A version's public payload is projected in the same SQLite commit as its owner.
-- Stable keys and narrow index probes keep message bodies out of catalog rows.
CREATE VIEW zeek_catalog_projection(kind,id,owner,relation,position,archived,deleted,body) AS
SELECT 'workspace', id, NULL, NULL, created_at, archived_at IS NOT NULL, deleted_at IS NOT NULL,
    json_object('id',id,'version',version,'created_at',created_at,'updated_at',updated_at,
        'root_path',canonical_root,'name',display_name,'description',description,'aliases',json(aliases),
        'modified_at',profile_modified_at,'archived',json(iif(archived_at IS NULL,'false','true')),
        'deleted_at',deleted_at,'configuration_version',configuration_version,'vcs_kind',vcs_kind,
        'execution_backends',json('[]'),'diagnostics',json('[]'))
FROM zeek_workspaces
UNION ALL
SELECT 'session',id,workspace_id,parent_session_id,created_at,archived_at IS NOT NULL,deleted_at IS NOT NULL,
    json_object('id',id,'version',version,'created_at',created_at,'updated_at',updated_at,
        'workspace_id',workspace_id,'title',title,'execution_mode',execution_mode,
        'model_ref',model_ref,'reasoning_effort',reasoning_effort,'permission_level',permission_level,
        'parent_session_id',parent_session_id,'working_copy_id',working_copy_id,'active_run_id',active_run_id,
        'archived',json(iif(archived_at IS NULL,'false','true')),'context_epoch',context_epoch,
        'deleted_at',deleted_at,'purged_at',purged_at,'deletion_job_id',deletion_job_id)
FROM zeek_sessions
UNION ALL
SELECT 'turn',id,session_id,NULL,printf('%020d',ordinal),0,0,
    json_object('id',id,'version',version,'created_at',created_at,'updated_at',updated_at,
        'session_id',session_id,'ordinal',ordinal,'status',status,'input',json(input_json),
        'effective_run_id',effective_run_id)
FROM zeek_turns
UNION ALL
SELECT 'run',id,session_id,turn_id,created_at,0,0,snapshot_json FROM zeek_runs
UNION ALL
SELECT 'development',id,session_id,NULL,json_extract(snapshot_json,'$.created_at'),0,0,snapshot_json
FROM zeek_developments;

-- A revoked link or a deletion makes a pre-deletion cursor unsafe to replay.
CREATE TRIGGER zeek_catalog_link_removed AFTER DELETE ON zeek_session_messages BEGIN
    UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
END;
CREATE TRIGGER zeek_catalog_link_changed AFTER UPDATE OF frozen_version,message_id,session_id
ON zeek_session_messages BEGIN
    UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
END;

CREATE TRIGGER zeek_catalog_insert_workspace AFTER INSERT ON zeek_workspaces BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    SELECT * FROM zeek_catalog_projection WHERE kind='workspace' AND id=NEW.id;
END;
CREATE TRIGGER zeek_catalog_change_workspace AFTER UPDATE ON zeek_workspaces BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    SELECT * FROM zeek_catalog_projection WHERE kind='workspace' AND id=NEW.id;
END;
CREATE TRIGGER zeek_catalog_delete_workspace AFTER DELETE ON zeek_workspaces BEGIN
    UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
    DELETE FROM zeek_catalog_versions WHERE kind='workspace' AND id=OLD.id;
END;
CREATE TRIGGER zeek_catalog_retire_workspace AFTER UPDATE OF deleted_at ON zeek_workspaces
WHEN OLD.deleted_at IS NOT NEW.deleted_at BEGIN
    UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
    DELETE FROM zeek_catalog_versions WHERE kind='workspace' AND id=NEW.id AND deleted=0;
END;

CREATE TRIGGER zeek_catalog_insert_session AFTER INSERT ON zeek_sessions BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    SELECT * FROM zeek_catalog_projection WHERE kind='session' AND id=NEW.id;
END;
CREATE TRIGGER zeek_catalog_change_session AFTER UPDATE ON zeek_sessions
WHEN OLD.permission_revision=NEW.permission_revision AND
    (OLD.context_revision=NEW.context_revision OR OLD.version<>NEW.version) BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    SELECT * FROM zeek_catalog_projection WHERE kind='session' AND id=NEW.id;
END;
CREATE TRIGGER zeek_catalog_delete_session AFTER DELETE ON zeek_sessions BEGIN
    UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
    DELETE FROM zeek_catalog_versions WHERE kind='session' AND id=OLD.id;
END;
CREATE TRIGGER zeek_catalog_retire_session AFTER UPDATE OF deleted_at ON zeek_sessions
WHEN OLD.deleted_at IS NOT NEW.deleted_at BEGIN
    UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
    DELETE FROM zeek_catalog_versions WHERE kind='session' AND id=NEW.id AND deleted=0;
END;

CREATE TRIGGER zeek_catalog_insert_turn AFTER INSERT ON zeek_turns BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    SELECT * FROM zeek_catalog_projection WHERE kind='turn' AND id=NEW.id;
END;
CREATE TRIGGER zeek_catalog_change_turn AFTER UPDATE ON zeek_turns BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    SELECT * FROM zeek_catalog_projection WHERE kind='turn' AND id=NEW.id;
END;
CREATE TRIGGER zeek_catalog_delete_turn AFTER DELETE ON zeek_turns BEGIN
    UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
    DELETE FROM zeek_catalog_versions WHERE kind='turn' AND id=OLD.id;
END;

CREATE TRIGGER zeek_catalog_insert_run AFTER INSERT ON zeek_runs BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    SELECT * FROM zeek_catalog_projection WHERE kind='run' AND id=NEW.id;
END;
CREATE TRIGGER zeek_catalog_change_run AFTER UPDATE OF snapshot_json ON zeek_runs BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    SELECT * FROM zeek_catalog_projection WHERE kind='run' AND id=NEW.id;
END;
CREATE TRIGGER zeek_catalog_delete_run AFTER DELETE ON zeek_runs BEGIN
    UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
    DELETE FROM zeek_catalog_versions WHERE kind='run' AND id=OLD.id;
END;

CREATE TRIGGER zeek_catalog_insert_development AFTER INSERT ON zeek_developments BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    SELECT * FROM zeek_catalog_projection WHERE kind='development' AND id=NEW.id;
END;
CREATE TRIGGER zeek_catalog_change_development AFTER UPDATE OF snapshot_json ON zeek_developments BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    SELECT * FROM zeek_catalog_projection WHERE kind='development' AND id=NEW.id;
END;
CREATE TRIGGER zeek_catalog_delete_development AFTER DELETE ON zeek_developments BEGIN
    UPDATE zeek_catalog_safety SET invalidation=invalidation+1;
    DELETE FROM zeek_catalog_versions WHERE kind='development' AND id=OLD.id;
END;
