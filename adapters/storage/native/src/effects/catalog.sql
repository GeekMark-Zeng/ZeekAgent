CREATE TRIGGER zeek_operation_catalog_insert AFTER INSERT ON zeek_operations BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('operation',NEW.id,NEW.run_id,NEW.job_id,NEW.id,0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_operation_catalog_update AFTER UPDATE OF version ON zeek_operations BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('operation',NEW.id,NEW.run_id,NEW.job_id,NEW.id,0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_process_catalog_insert AFTER INSERT ON zeek_processes BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('process',NEW.id,NEW.run_id,NEW.job_id,NEW.id,0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_process_catalog_update AFTER UPDATE OF version ON zeek_processes BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('process',NEW.id,NEW.run_id,NEW.job_id,NEW.id,0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_approval_catalog_insert AFTER INSERT ON zeek_approvals BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('approval',NEW.id,NEW.run_id,NEW.job_id,NEW.id,0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_approval_catalog_update AFTER UPDATE OF version ON zeek_approvals BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('approval',NEW.id,NEW.run_id,NEW.job_id,NEW.id,0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_grant_catalog_insert AFTER INSERT ON zeek_grants BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('grant',NEW.id,NEW.scope,NEW.scope_id,NEW.id,0,0,NEW.snapshot_json);
END;
CREATE TRIGGER zeek_grant_catalog_update AFTER UPDATE OF version ON zeek_grants BEGIN
    INSERT INTO zeek_catalog_versions(kind,id,owner,relation,position,archived,deleted,body)
    VALUES('grant',NEW.id,NEW.scope,NEW.scope_id,NEW.id,0,0,NEW.snapshot_json);
END;
