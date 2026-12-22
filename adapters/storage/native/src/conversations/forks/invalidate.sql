-- Invalidate every session using this physical workspace before a tool
-- may change files. A child candidate is never an authoritative workspace.
CREATE TRIGGER invalidate_snapshot_at_dispatch AFTER UPDATE OF status ON zeek_operations
WHEN NEW.status IN ('running','unknown') AND OLD.status<>NEW.status
     AND json_extract(NEW.snapshot_json,'$.execution_context.working_copy_id') IS NOT NULL
     AND NOT EXISTS(SELECT 1 FROM zeek_invocations WHERE id=json_extract(NEW.snapshot_json,'$.invocation_id')
                    AND json_extract(snapshot_json,'$.kind')='subagent')
BEGIN
    -- Invalidate even a read. Only host-classified in-root reads and bound
    -- model attempts retain a *candidate* for a later full tree comparison.
    -- Unknown effects always discard it, including on process restart.
    UPDATE zeek_copy_snapshot_cursors SET effect_epoch=effect_epoch+1,snapshot_epoch=NULL,
       snapshot_id=CASE WHEN NEW.status='running' AND (
          (json_extract(NEW.snapshot_json,'$.normalized_action.workspace_observation')=1
           AND json_extract(NEW.snapshot_json,'$.normalized_action.tool')='read_file'
           AND json_extract(NEW.snapshot_json,'$.normalized_action.adapter')='read_file')
          OR (json_extract(NEW.snapshot_json,'$.normalized_action.tool')='model_request'
              AND NEW.logical_key LIKE 'model/%' AND EXISTS(
                SELECT 1 FROM zeek_attempts a WHERE a.id=substr(NEW.logical_key,7)
                 AND a.run_id=NEW.run_id AND a.kind='model' AND a.status='running'
                 AND a.invocation_id=json_extract(NEW.snapshot_json,'$.invocation_id'))))
       THEN snapshot_id ELSE NULL END
     WHERE working_copy_id IN (SELECT id FROM zeek_working_copies WHERE workspace_id=(
         SELECT workspace_id FROM zeek_working_copies
          WHERE id=json_extract(NEW.snapshot_json,'$.execution_context.working_copy_id')
     ));
END;

-- Never revive an old observation if the active reader saw another version,
-- even if the file changes back before the next snapshot. File artifacts
-- are matched by both the observed relative path and the whole-file digest.
CREATE TRIGGER validate_observed_snapshot AFTER UPDATE OF status ON zeek_operations
WHEN OLD.status='running' AND NEW.status IN ('succeeded','failed')
     AND json_extract(NEW.snapshot_json,'$.normalized_action.workspace_observation')=1
     AND NOT EXISTS(SELECT 1 FROM zeek_invocations WHERE id=json_extract(NEW.snapshot_json,'$.invocation_id')
                    AND json_extract(snapshot_json,'$.kind')='subagent')
BEGIN
    UPDATE zeek_copy_snapshot_cursors SET snapshot_id=NULL,snapshot_epoch=NULL
     WHERE snapshot_id IS NOT NULL
       AND working_copy_id IN (SELECT id FROM zeek_working_copies WHERE workspace_id=(
           SELECT workspace_id FROM zeek_working_copies
            WHERE id=json_extract(NEW.snapshot_json,'$.execution_context.working_copy_id')))
       AND (NEW.status<>'succeeded' OR NOT EXISTS(
          SELECT 1 FROM zeek_artifacts f
           WHERE json_extract(f.snapshot_json,'$.origin.snapshot_id')=zeek_copy_snapshot_cursors.snapshot_id
             AND json_extract(f.snapshot_json,'$.origin.snapshot_role')='file'
             AND json_extract(f.snapshot_json,'$.status')='ready'
             AND json_extract(f.snapshot_json,'$.filename')=json_extract(NEW.snapshot_json,'$.result.path')
             AND json_extract(f.snapshot_json,'$.digest')=json_extract(NEW.snapshot_json,'$.result.digest')
       ));
END;
