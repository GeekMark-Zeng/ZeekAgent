//! Keep a single interrupted external write on its original tool cursor.
//! Neither matching path contents nor a restart confirms an outcome.
use super::super::{journal, recovery};
use super::*;
use crate::{configuration, effects};
use zeekagent_runtime::{Cursor, Step};

pub(crate) struct ExternalCheckpoint {
    operation: String,
    version: i64,
    prior: String,
    run: Run,
}

impl ExternalCheckpoint {
    fn verify(
        db: &Connection,
        req: &Call,
        run: &Run,
        op: &Value,
        saved: &Value,
        status: &str,
    ) -> Result<String> {
        let facts = run.facts(db)?;
        let actor = field(op, "invocation_id")?;
        let tool = field(&op["normalized_action"], "adapter")?;
        let operation = field(op, "id")?;
        if !run.slot
            || run.workspace.is_none()
            || run.copy.is_none()
            || run.snapshot["graph_version"] != "zeek-native-v1"
            || !effects::external::eligible_run(&run.snapshot, &run.config)
            || op["status"] != "unknown"
            || op["run_id"] != run.id
            || op["generation"] != run.generation
            || op["target"]["workspace_id"] != json!(run.workspace)
            || facts.pending_input || facts.pending_approval || facts.pending_question
            || facts.active_children || facts.awaiting_children
            || saved["epoch"] != req.epoch
            || saved["permission_revision"] != super::super::permission_revision(db, &run.session)?
            || saved["permission_revision"] != op["permission_epoch"]
            || !configuration::allowed_tools(db, &run.config)?.contains(tool)
            || db.prepare_cached(
                "SELECT 1 FROM zeek_operations WHERE run_id=?1 AND id<>?2 AND status IN ('unknown','running')
                 UNION ALL SELECT 1 FROM zeek_processes WHERE run_id=?1 AND status NOT IN ('exited','failed')"
            )?.exists(params![run.id,operation])?
        {
            return Err(broken());
        }
        run.validate_binding(db)?;
        let cursor = Cursor::resume(saved["state"].clone(), &run.id, run.generation, actor)
            .map_err(|_| broken())?;
        if cursor.step() != Step::Tools {
            return Err(broken());
        }
        let base = cursor.tool_key();
        let edit = effects::edits::replacement(db, &run.id, run.generation, actor, &base, None)?;
        if op["edited_from_approval_id"].as_str() != edit.as_ref().map(|v| v.approval.as_str()) {
            return Err(broken());
        }
        let key = edit.map_or(base, |item| item.key);
        let attempt =
            effects::external::interrupted_attempt(db, req, op, &key, status, run.permission)?;
        if saved["journal_digest"]
            != recovery::journal_position(db, run, Some((&attempt, operation)))?
        {
            return Err(broken());
        }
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
        let Some(id) = db.prepare_cached(
            "SELECT id FROM zeek_operations WHERE run_id=? AND generation=? AND status='unknown'
              AND json_extract(snapshot_json,'$.normalized_action.kind')='external_file'"
        )?.query_row(params![run.id,run.generation], |r|r.get::<_,String>(0)).optional()? else {
            return Ok(false);
        };
        let (Ok(saved), Ok(op)) = (confirmed(db, run), effects::get(db, &id)) else {
            return Ok(false);
        };
        let Ok(attempt) = Self::verify(db, req, run, &op, &saved, "running") else {
            return Ok(false);
        };
        journal::lose_attempt(db, req, run, &attempt)?;
        Ok(true)
    }

    pub(crate) fn capture(db: &Connection, req: &Call, op: &Value) -> Result<Self> {
        let run = Run::load(db, field(op, "run_id")?)?;
        if run.status != Status::RecoveryRequired || run.worker.is_some() {
            return Err(broken());
        }
        let saved = confirmed(db, &run)?;
        Self::verify(db, req, &run, op, &saved, "failed")?;
        Ok(Self {
            operation: field(op, "id")?.into(),
            version: op["version"].as_i64().ok_or_else(broken)?,
            prior: field(&saved, "digest")?.into(),
            run,
        })
    }

    pub(crate) fn finish(self, db: &Connection, req: &Call, op: &Value) -> Result<()> {
        let mut current = confirmed(db, &self.run)?;
        if op["id"] != self.operation
            || op["run_id"] != self.run.id
            || op["status"] != "succeeded"
            || op["version"].as_i64() != self.version.checked_add(1)
            || current["digest"] != self.prior
            || op["result"] != effects::file_result(db, &self.operation)?
        {
            return Err(broken());
        }
        effects::ensure_settled(db, Some(&self.run.id), None)?;
        publish(db, req, self.run, current["state"].take())?;
        Ok(())
    }
}
