//! Change only the watermark of a pending tool cursor after its single
//! interrupted request has been reconciled. The user still has to resume it.
use super::super::{journal, recovery};
use super::*;
use crate::effects;
use zeekagent_runtime::{Cursor, Step};

pub(crate) struct McpCheckpoint {
    operation: String,
    version: i64,
    digest: String,
    run: Run,
}

impl McpCheckpoint {
    fn verify(
        db: &Connection,
        req: &Call,
        run: &Run,
        op: &Value,
        saved: &Value,
        attempt_status: &str,
    ) -> Result<String> {
        let facts = run.facts(db)?;
        if !run.slot
            || run.snapshot["graph_version"] != "zeek-native-v1"
            || op["status"] != "unknown"
            || op["generation"] != run.generation
            || op["normalized_action"]["kind"] != "mcp_round"
            || facts.pending_input
            || facts.pending_approval
            || facts.pending_question
            || facts.active_children
            || facts.awaiting_children
            || saved["epoch"] != req.epoch
            || saved["permission_revision"] != super::super::permission_revision(db, &run.session)?
            || saved["permission_revision"] != op["permission_epoch"]
            || op["target"]["session_id"] != run.session
        {
            return Err(broken());
        }
        run.validate_binding(db)?;
        let actor = field(op, "invocation_id")?;
        let cursor = Cursor::resume(saved["state"].clone(), &run.id, run.generation, actor)
            .map_err(|_| broken())?;
        let round = op["normalized_action"]["round"]
            .as_u64()
            .ok_or_else(broken)?;
        let base = cursor.tool_key();
        let edit = effects::edits::replacement(db, &run.id, run.generation, actor, &base, None)?;
        let key = edit.map_or(base, |revision| revision.key);
        let execution = format!("{key}/mcp/{round}");
        if cursor.step() != Step::Tools {
            return Err(broken());
        }
        let attempt=db.prepare_cached(
            "SELECT a.id FROM zeek_operations o JOIN zeek_operations p ON p.run_id=o.run_id
             JOIN zeek_effect_permits e ON e.operation_id=o.id
             JOIN zeek_invocations i ON i.id=e.invocation_id AND i.run_id=o.run_id AND i.generation=o.generation
             JOIN zeek_attempts a ON a.id=e.attempt_id AND a.invocation_id=i.id AND a.run_id=o.run_id
             WHERE o.id=? AND o.logical_key=? AND p.id=? AND p.logical_key=? AND p.status='not_started'
                AND i.id=? AND i.status='running' AND i.parent_id IS NULL AND json_extract(i.snapshot_json,'$.kind')='main_agent'
                AND e.permission_revision=? AND a.execution_key=o.logical_key AND a.kind='tool' AND a.status=?"
        )?.query_row(params![op["id"].as_str(),execution,op["normalized_action"]["parent_operation_id"].as_str(),key,actor,
            op["permission_epoch"].as_i64(),attempt_status],|r|r.get(0)).optional()?.ok_or_else(broken)?;
        let parent = effects::get(db, field(&op["normalized_action"], "parent_operation_id")?)?;
        effects::mcp::check_lineage(&parent, op)?;
        effects::mcp::require_permit(db, &parent, op)?;
        Ok(attempt)
    }

    pub(in crate::execution) fn interrupt(
        db: &Connection,
        req: &Call,
        run: &mut Run,
    ) -> Result<bool> {
        if run.status != Status::Running || run.worker.is_none() {
            return Ok(false);
        }
        let Some(id)=db.prepare_cached(
            "SELECT id FROM zeek_operations o WHERE run_id=? AND generation=? AND status='unknown'
            AND json_extract(snapshot_json,'$.normalized_action.kind')='mcp_round'
            AND NOT EXISTS(SELECT 1 FROM zeek_operations x WHERE x.run_id=o.run_id AND x.id<>o.id AND x.status IN ('unknown','running'))
            AND NOT EXISTS(SELECT 1 FROM zeek_processes p WHERE p.run_id=o.run_id AND p.status NOT IN ('exited','failed'))"
        )?.query_row(params![run.id,run.generation],|r|r.get::<_,String>(0)).optional()? else{return Ok(false);};
        let Ok(mut saved) = confirmed(db, run) else {
            return Ok(false);
        };
        let Ok(op) = effects::get(db, &id) else {
            return Ok(false);
        };
        let Ok(attempt) = Self::verify(db, req, run, &op, &saved, "running") else {
            return Ok(false);
        };
        if saved["journal_digest"] != recovery::journal_position(db, run, Some((&attempt, &id)))? {
            return Ok(false);
        }
        journal::lose_attempt(db, req, run, &attempt)?;
        publish(db, req, Run::load(db, &run.id)?, saved["state"].take())?;
        *run = Run::load(db, &run.id)?;
        Ok(true)
    }

    pub(crate) fn capture(db: &Connection, req: &Call, op: &Value) -> Result<Self> {
        let run = Run::load(db, field(op, "run_id")?)?;
        if run.status != Status::RecoveryRequired || run.worker.is_some() {
            return Err(broken());
        }
        let saved = confirmed(db, &run)?;
        Self::verify(db, req, &run, op, &saved, "failed")?;
        recovery::require_boundary(db, &run, &saved)?;
        Ok(Self {
            operation: field(op, "id")?.into(),
            version: op["version"].as_i64().ok_or_else(broken)?,
            digest: field(&saved, "digest")?.into(),
            run,
        })
    }

    pub(crate) fn finish(self, db: &Connection, req: &Call, op: &Value) -> Result<()> {
        if op["id"] != self.operation
            || op["run_id"] != self.run.id
            || op["status"] != "succeeded"
            || op["version"].as_i64() != self.version.checked_add(1)
            || op["result"]["reconciled"] != true
        {
            return Err(broken());
        }
        let mut current = confirmed(db, &self.run)?;
        if current["digest"] != self.digest {
            return Err(broken());
        }
        crate::effects::ensure_settled(db, Some(&self.run.id), None)?;
        publish(db, req, self.run, current["state"].take())?;
        Ok(())
    }
}
