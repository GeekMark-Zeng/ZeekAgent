-- Invalidate every session using this physical workspace before a tool
-- may change files. A child candidate is never an authoritative workspace.
CREATE TRIGGER invalidate_snapshot_at_dispatch AFTER UPDATE OF status ON zeek_operations
WHEN NEW.status IN ('running','unknown') AND OLD.status<>NEW.status
     AND json_extract(NEW.snapshot_json,'$.execution_context.working_copy_id') IS NOT NULL
     AND NOT EXISTS(SELECT 1 FROM zeek_invocations WHERE id=json_extract(NEW.snapshot_json,'$.invocation_id')
                    AND json_extract(snapshot_json,'$.kind')='subagent')
BEGIN
    UPDATE zeek_copy_snapshot_cursors SET effect_epoch=effect_epoch+1,snapshot_epoch=NULL,snapshot_id=NULL
     WHERE working_copy_id IN (SELECT id FROM zeek_working_copies WHERE workspace_id=(
         SELECT workspace_id FROM zeek_working_copies
          WHERE id=json_extract(NEW.snapshot_json,'$.execution_context.working_copy_id')
     ));
END;
