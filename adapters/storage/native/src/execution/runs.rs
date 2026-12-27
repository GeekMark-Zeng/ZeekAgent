//! Load every decision from one committed owner and persist changes to its
//! session, turn, development and event stream in the same transaction.
use std::sync::OnceLock;
use std::time::Instant;

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_kernel::{Decision, EffectState, Facts, Rejected, Transition, decide};
use zeekagent_security::PermissionLevel;

use super::{Lease, Status, conflict, field, transaction};
use crate::{Call, Error, Result, conversations::digest, emit, new_id, visible_run};

pub(super) fn refusal(reason: Rejected) -> Error {
    match reason {
        Rejected::UnknownEffect => Error::new(409, "operation_result_unknown", &reason.to_string()),
        Rejected::InvalidAction => Error::new(422, "invalid_request", &reason.to_string()),
        _ => conflict(&reason.to_string()),
    }
}

fn clock() -> (&'static str, i64) {
    static CLOCK: OnceLock<(String, Instant)> = OnceLock::new();
    let (epoch, start) = CLOCK.get_or_init(|| (new_id("clock"), Instant::now()));
    (
        epoch,
        start.elapsed().as_nanos().try_into().unwrap_or(i64::MAX),
    )
}

pub(super) struct Run {
    pub id: String,
    pub session: String,
    pub turn: String,
    pub thread: String,
    pub workspace: Option<String>,
    pub copy: Option<String>,
    pub worker: Option<String>,
    pub slot: bool,
    pub version: i64,
    pub generation: i64,
    pub status: Status,
    pub snapshot: Value,
    pub config: Value,
    pub permission: PermissionLevel,
    pub enabled: bool,
    imported: bool,
    clock_epoch: Option<String>,
    clock_ns: Option<i64>,
}

fn malformed() -> Error {
    Error::new(
        503,
        "dependency_unavailable",
        "The stored run requires an integrity review.",
    )
}

/// Loading a managed source must check the same frozen configuration,
/// generation and adoption receipt as claiming the original execution.
pub(crate) fn managed_source(db: &Connection, id: &str) -> Result<(Value, Value)> {
    let run = Run::load(db, id)?;
    // An authenticated archive can provide evidence for explicit reissue.
    // The archived run itself remains disabled.
    if !run.status.terminal() || (!run.enabled && !run.imported) {
        return Err(conflict("The managed source is not available."));
    }
    if !run.imported && run.snapshot["graph_version"] != "zeek-native-v1" {
        return Err(malformed());
    }
    Ok((run.snapshot, run.config))
}

impl Run {
    pub fn load(db: &Connection, id: &str) -> Result<Self> {
        visible_run(db, id)?;
        let mut query=db.prepare_cached(
            "SELECT r.session_id,r.turn_id,r.thread_id,s.workspace_id,s.working_copy_id,r.worker_owner,
               r.slot_session_id IS NOT NULL,r.version,r.generation,r.snapshot_json,c.snapshot_json,
               s.permission_level,s.archived_at IS NULL AND w.archived_at IS NULL,r.clock_epoch,r.clock_last_ns
             FROM zeek_runs r JOIN zeek_sessions s ON s.id=r.session_id
             LEFT JOIN zeek_workspaces w ON w.id=s.workspace_id
             JOIN zeek_turns t ON t.id=r.turn_id AND t.session_id=s.id
             JOIN zeek_graph_threads g ON g.thread_id=r.thread_id AND g.session_id=s.id
             JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
             WHERE r.id=?1 AND (r.slot_session_id IS NULL OR s.active_run_id=r.id)
               AND g.config_digest=c.digest AND g.status=r.status
               AND r.id=json_extract(r.snapshot_json,'$.id')
               AND r.turn_id=json_extract(r.snapshot_json,'$.turn_id')
               AND s.id=json_extract(r.snapshot_json,'$.session_id')
               AND r.version=json_extract(r.snapshot_json,'$.version')
               AND r.status=json_extract(r.snapshot_json,'$.status')
               AND r.generation=json_extract(r.snapshot_json,'$.generation')
               AND r.thread_id=json_extract(r.snapshot_json,'$.thread_id')
               AND c.digest=json_extract(r.snapshot_json,'$.config_digest')
               AND g.graph_version=json_extract(r.snapshot_json,'$.graph_version')"
        )?;
        let mut rows = query.query([id])?;
        let row = rows.next()?.ok_or_else(malformed)?;
        let snapshot: Value = serde_json::from_str(&row.get::<_, String>(9)?)?;
        let raw: String = row.get(10)?;
        let mut config: Value = serde_json::from_str(&raw)?;
        let imported = snapshot["graph_version"] != "zeek-native-v1"
            && crate::history::legacy_config(db, id, field(&snapshot, "config_digest")?, &raw)?;
        if (!imported && snapshot["config_digest"] != digest(&config)?)
            || snapshot["development_id"] != config["development_id"]
        {
            return Err(malformed());
        }
        if !imported {
            crate::hyper::handover::restore(db, &snapshot, &mut config)?;
        }
        let granted: PermissionLevel = if imported {
            // Legacy rows are view-only. Never infer a native write grant from old configuration.
            PermissionLevel::WorkspaceReadonly
        } else {
            serde_json::from_value(config["permission_level"].clone())?
        };
        let session: PermissionLevel = serde_json::from_value(Value::String(row.get(11)?))?;
        let granted =
            if !imported && let Some(item) = config["execution_limit"]["work_item_id"].as_str() {
                let id: String = row.get(0)?;
                granted.min(crate::hyper::preferences::effective(db, item, &id)?)
            } else {
                granted
            };
        Ok(Self {
            id: id.to_owned(),
            session: row.get(0)?,
            turn: row.get(1)?,
            thread: row.get(2)?,
            workspace: row.get(3)?,
            copy: row.get(4)?,
            worker: row.get(5)?,
            slot: row.get(6)?,
            version: row.get(7)?,
            generation: row.get(8)?,
            status: serde_json::from_value(snapshot["status"].clone())?,
            permission: granted.min(session),
            enabled: !imported && row.get(12)?,
            imported,
            clock_epoch: row.get(13)?,
            clock_ns: row.get(14)?,
            snapshot,
            config,
        })
    }

    pub fn leased(db: &Connection, req: &Call, lease: &Lease) -> Result<Self> {
        transaction(db, req)?;
        Self::owned(db, &req.epoch, lease)
    }

    fn owned(db: &Connection, epoch: &str, lease: &Lease) -> Result<Self> {
        let current = Self::load(db, &lease.run_id)?;
        current.check_generation(lease.generation)?;
        if lease.epoch != epoch
            || !current.slot
            || current.worker.as_ref() != Some(&lease.token)
            || current.session != lease.session_id
            || current.turn != lease.turn_id
            || current.workspace != lease.workspace_id
            || current.copy != lease.working_copy_id
            || current.config != lease.configuration
            || !matches!(current.status, Status::Running | Status::Cancelling)
        {
            return Err(refusal(Rejected::LostWorker));
        }
        Ok(current)
    }

    pub fn current_authority(&self, db: &Connection) -> Result<()> {
        if self.status != Status::Running {
            return Err(conflict("The run cannot start another operation."));
        }
        self.validate_binding(db)
    }

    pub(super) fn validate_binding(&self, db: &Connection) -> Result<()> {
        if let Some(frozen) = self.config.get("historical_boundary")
            && (frozen["permission_revision"] != super::permission_revision(db, &self.session)?
                || self.config["context_epoch"]
                    != crate::conversations::current(db, "session", &self.session)?["context_epoch"])
        {
            return Err(conflict(
                "Permissions or context changed after the historical review.",
            ));
        }
        if !self.config["replay_preview_id"].is_null()
            && (self.config["replay_permission_revision"]
                != super::permission_revision(db, &self.session)?
                || self.config["context_epoch"]
                    != crate::conversations::current(db, "session", &self.session)?["context_epoch"])
        {
            return Err(conflict(
                "Permissions or context changed after replay admission.",
            ));
        }
        if !self.enabled || self.snapshot["awaiting_children"] == true {
            return Err(conflict("The run cannot start another operation."));
        }
        if self.config["workspace_id"].as_str() != self.workspace.as_deref()
            || self.config["working_copy_id"].as_str() != self.copy.as_deref()
        {
            return Err(malformed());
        }
        crate::hyper::validate_mandate(db, &self.snapshot, &self.config)?;
        if let Some(copy) = &self.copy {
            let identity:String=db.query_row(
                "SELECT w.root_identity FROM zeek_working_copies c JOIN zeek_workspaces w ON w.id=c.workspace_id
                  WHERE c.id=? AND c.workspace_id=? AND c.session_id=? AND c.status='ready'
                    AND c.capture_job_id IS NULL AND w.deleted_at IS NULL AND w.archived_at IS NULL",
                params![copy,self.workspace,self.session], |r|r.get(0)
            ).optional()?.ok_or_else(||conflict("The working copy is not available."))?;
            if self.config["workspace_identity"] != serde_json::from_str::<Value>(&identity)? {
                return Err(conflict("The workspace identity changed."));
            }
        } else if self.workspace.is_some() {
            return Err(malformed());
        }
        // A model-free workflow still needs a pinned graph and the same
        // workspace authority. It cannot start a model attempt.
        if self.config["workflow"].is_object()
            && self.config.get("model_ref") == Some(&Value::Null)
            && self.snapshot["workflow_version_id"]
                .as_str()
                .is_some_and(|id| !id.is_empty())
        {
            return Ok(());
        }
        let selected =
            crate::providers::admitted_binding(db, self.workspace.as_deref(), &self.config)?;
        if self.config["model_source_id"] != selected.source().id
            || self.config["model_revision"] != selected.source().version
            || self.config["model_binding_digest"]
                != format!("sha256:{}", hex::encode(selected.fingerprint()))
        {
            return Err(conflict("The selected provider changed since admission."));
        }
        Ok(())
    }

    pub fn check_generation(&self, expected: i64) -> Result<()> {
        if expected != self.generation {
            return Err(Error::new(
                409,
                "run_generation_conflict",
                "The run generation changed.",
            )
            .details(
                json!({"expected_generation":expected,"current_generation":self.generation}),
            ));
        }
        Ok(())
    }

    pub fn check_version(&self, req: &Call) -> Result<()> {
        let version = req.version.ok_or_else(|| {
            Error::new(428, "version_required", "An If-Match version is required.")
        })?;
        if version != self.version {
            return Err(
                Error::new(412, "version_conflict", "The run version changed.")
                    .details(json!({"expected_version":version,"current_version":self.version})),
            );
        }
        Ok(())
    }

    pub fn lease(&self, req: &Call, worker: &str) -> Result<Lease> {
        Ok(Lease {
            epoch: req.epoch.clone(),
            run_id: self.id.clone(),
            generation: self.generation,
            worker: worker.to_owned(),
            token: self.worker.clone().ok_or_else(malformed)?,
            session_id: self.session.clone(),
            turn_id: self.turn.clone(),
            workspace_id: self.workspace.clone(),
            working_copy_id: self.copy.clone(),
            configuration: self.config.clone(),
            run: self.snapshot.clone(),
        })
    }

    pub fn scope(&self) -> Value {
        json!({"session_id":self.session,"turn_id":self.turn,"run_id":self.id,"generation":self.generation})
    }

    pub fn event(&self, db: &Connection, req: &Call, kind: &str, body: Value) -> Result<()> {
        emit(db, req, kind, body, self.scope())?;
        Ok(())
    }

    pub fn facts(&self, db: &Connection) -> Result<Facts> {
        let mut query=db.prepare_cached(
            "SELECT EXISTS(SELECT 1 FROM zeek_operations WHERE run_id=?1 AND status='unknown')
                OR EXISTS(SELECT 1 FROM zeek_processes WHERE run_id=?1 AND status='recovery_required'),
                EXISTS(SELECT 1 FROM zeek_operations WHERE run_id=?1 AND status='running')
                OR EXISTS(SELECT 1 FROM zeek_processes WHERE run_id=?1 AND status IN ('starting','running','stopping')),
                EXISTS(SELECT 1 FROM zeek_invocations WHERE run_id=?1 AND parent_id IS NOT NULL
                   AND status NOT IN ('cancelled','failed','succeeded')),
                EXISTS(SELECT 1 FROM zeek_run_inputs WHERE run_id=?1 AND status='pending'),
                EXISTS(SELECT 1 FROM zeek_run_questions WHERE run_id=?1 AND status='pending'),
                EXISTS(SELECT 1 FROM zeek_approvals WHERE run_id=?1 AND status='pending'),
                NOT EXISTS(SELECT 1 FROM zeek_run_dispositions WHERE run_id=?1 AND generation=?2
                  AND input_revision=(SELECT count(*) FROM zeek_run_inputs WHERE run_id=?1 AND status='applied')
                  AND config_digest=?3 AND decision IN ('verified','not_required'))"
        )?;
        let mut rows = query.query(params![
            self.id,
            self.generation,
            field(&self.snapshot, "config_digest")?
        ])?;
        let row = rows.next()?.ok_or_else(malformed)?;
        let pending_input = self.snapshot["pending_input_ids"]
            .as_array()
            .ok_or_else(malformed)?;
        let pending_approval = self.snapshot["pending_approval_ids"]
            .as_array()
            .ok_or_else(malformed)?;
        Ok(Facts {
            status: self.status,
            owns_worker: self.worker.is_some(),
            owns_session: self.slot,
            awaiting_children: self.snapshot["awaiting_children"] == true,
            effects: if row.get(0)? {
                EffectState::Unknown
            } else if row.get(1)? {
                EffectState::Active
            } else {
                EffectState::Clear
            },
            active_children: row.get::<_, bool>(2)?
                && !(matches!(self.status, Status::WaitingInput | Status::WaitingApproval)
                    && crate::workflows::only_suspended_root(db, &self.id, self.generation)?),
            pending_input: !pending_input.is_empty()
                || row.get(3)?
                || !self.snapshot["pending_hyper_adoption"].is_null(),
            pending_question: row.get(4)?,
            pending_approval: !pending_approval.is_empty() || row.get(5)?,
            verified_continuation: false,
            verification_pending: row.get(6)?,
        })
    }

    pub fn plan(&self, db: &Connection, change: Transition<'_>) -> Result<Decision> {
        decide(self.facts(db)?, change).map_err(refusal)
    }

    fn active_time(&mut self, active: bool) -> Result<()> {
        let (epoch, now) = clock();
        if let Some(start) = self.clock_ns
            && self.clock_epoch.as_deref() == Some(epoch)
        {
            let elapsed = self.snapshot["elapsed_ms"].as_i64().ok_or_else(malformed)?;
            let delta = now.saturating_sub(start).max(0) / 1_000_000;
            self.snapshot["elapsed_ms"] = json!(elapsed.checked_add(delta).ok_or_else(malformed)?);
        }
        self.clock_epoch = active.then(|| epoch.to_owned());
        self.clock_ns = active.then_some(now);
        Ok(())
    }

    /// For journal mutations which do not change worker or session ownership.
    pub fn save(&mut self, db: &Connection, req: &Call) -> Result<()> {
        self.persist(db, req, self.worker.clone(), self.slot)
    }

    fn persist(
        &mut self,
        db: &Connection,
        req: &Call,
        worker: Option<String>,
        slot: bool,
    ) -> Result<()> {
        let next = self.version.checked_add(1).ok_or_else(malformed)?;
        let generation = self.snapshot["generation"].as_i64().ok_or_else(malformed)?;
        self.snapshot["version"] = json!(next);
        self.snapshot["updated_at"] = json!(req.now);
        self.snapshot["status"] = json!(self.status);
        let active = worker.is_some() && self.status == Status::Running;
        if self.clock_ns.is_some() != active {
            self.active_time(active)?;
        }
        if db.execute(
            "UPDATE zeek_runs SET version=version+1,updated_at=?1,status=?2,generation=?3,
             slot_session_id=iif(?4,session_id,NULL),worker_owner=?5,snapshot_json=?6,
             active_since=iif(?7,coalesce(active_since,?1),NULL),clock_epoch=?8,clock_last_ns=?9
             WHERE id=?10 AND version=?11 AND generation=?12 AND worker_owner IS ?13",
            params![
                req.now,
                self.status.as_str(),
                generation,
                slot,
                worker,
                self.snapshot.to_string(),
                active,
                self.clock_epoch,
                self.clock_ns,
                self.id,
                self.version,
                self.generation,
                self.worker
            ],
        )? != 1
        {
            return Err(refusal(Rejected::LostWorker));
        }
        self.version = next;
        self.generation = generation;
        self.worker = worker;
        self.slot = slot;
        Ok(())
    }

    pub fn transition(
        &mut self,
        db: &Connection,
        req: &Call,
        plan: Decision,
        worker: Option<String>,
        reason: Option<&str>,
    ) -> Result<()> {
        if plan.owns_worker != worker.is_some() {
            return Err(malformed());
        }
        let previous = self.status;
        if previous != plan.status {
            zeekagent_kernel::validate(previous, plan.status).map_err(refusal)?;
        }
        self.persist_transition(db, req, plan, worker, reason)
    }

    /// Only the explicit, separately verified checkpoint path can revisit a
    /// failed or cancelled execution. Normal worker transitions remain terminal.
    pub(super) fn reopen(
        &mut self,
        db: &Connection,
        req: &Call,
        _proof: super::terminal::Permit,
    ) -> Result<()> {
        if !matches!(self.status, Status::Cancelled | Status::Failed)
            || self.slot
            || self.worker.is_some()
        {
            return Err(refusal(Rejected::InvalidContinuation));
        }
        if db.execute(
            "UPDATE zeek_development_executions SET status='queued'
             WHERE run_id=? AND development_id=? AND epoch=? AND status='settled'",
            params![
                self.id,
                field(&self.config, "development_id")?,
                self.config["development_epoch"].as_i64()
            ],
        )? != 1
        {
            return Err(conflict("The development permit has changed."));
        }
        self.activate(db, req)?;
        self.persist_transition(
            db,
            req,
            Decision {
                status: Status::RecoveryRequired,
                owns_session: true,
                owns_worker: false,
                awaiting_children: false,
            },
            None,
            Some("Explicit continuation approved. Waiting for the original execution slot."),
        )
    }

    fn persist_transition(
        &mut self,
        db: &Connection,
        req: &Call,
        plan: Decision,
        worker: Option<String>,
        reason: Option<&str>,
    ) -> Result<()> {
        let previous = self.status;
        if plan.owns_session != self.slot {
            let before = self.slot.then_some(&self.id);
            let after = plan.owns_session.then_some(&self.id);
            if db.execute(
                "UPDATE zeek_sessions SET active_run_id=?,version=version+1,updated_at=?
                 WHERE id=? AND active_run_id IS ? AND deleted_at IS NULL",
                params![after, req.now, self.session, before],
            )? != 1
            {
                return Err(conflict("Another run owns this session."));
            }
        }
        self.status = plan.status;
        if let Some(text) = reason.filter(|s| !s.trim().is_empty()) {
            self.snapshot["reason"] = json!(text);
        } else {
            self.snapshot
                .as_object_mut()
                .ok_or_else(malformed)?
                .remove("reason");
        }
        if plan.awaiting_children {
            self.snapshot["awaiting_children"] = json!(true);
        } else {
            self.snapshot
                .as_object_mut()
                .ok_or_else(malformed)?
                .remove("awaiting_children");
        }
        self.persist(db, req, worker, plan.owns_session)?;
        let turn_status = match self.status {
            Status::Succeeded => "completed",
            Status::Failed => "failed",
            Status::Cancelled => "cancelled",
            _ if self.slot => "active",
            _ => "queued",
        };
        if db.execute(
            "UPDATE zeek_turns SET version=version+1,updated_at=?,status=?
             WHERE id=? AND session_id=? AND effective_run_id=?",
            params![req.now,turn_status,self.turn,self.session,self.id]
        )?!=1 || db.execute(
            "UPDATE zeek_graph_threads SET status=? WHERE thread_id=? AND session_id=? AND status=?",
            params![self.status.as_str(),self.thread,self.session,previous.as_str()]
        )?!=1{return Err(malformed());}
        if previous == Status::Queued && self.status == Status::Running {
            self.activate(db, req)?;
        }
        if self.status.terminal() {
            self.settle(db, req)?;
            if self.snapshot["execution_limit"].is_null() {
                crate::hyper::handover::invalidate(db, req, &self.id)?;
            }
            if self.status == Status::Succeeded {
                crate::memory::extract_completed(db, req, &self.id)?;
            }
        }
        if !self.snapshot["execution_limit"].is_null()
            && previous != self.status
            && !previous.terminal()
        {
            crate::hyper::transition(db, req, &self.snapshot, &self.config)?;
        }
        self.event(
            db,
            req,
            if self.status.terminal() {
                "run.finished"
            } else {
                "run.status"
            },
            json!({"status":self.status,"version":self.version,"reason":self.snapshot["reason"]}),
        )
    }

    fn activate(&self, db: &Connection, req: &Call) -> Result<()> {
        let dev = field(&self.config, "development_id")?;
        let epoch = self.config["development_epoch"]
            .as_i64()
            .ok_or_else(malformed)?;
        if db.execute(
            "UPDATE zeek_development_executions SET status='active'
             WHERE run_id=? AND development_id=? AND epoch=? AND status='queued'",
            params![self.id,dev,epoch]
        )?!=1 || db.execute(
            "UPDATE zeek_developments SET status='active',revision=revision+1,snapshot_json=json_set(snapshot_json,
             '$.revision',revision+1,'$.status','active','$.active_run_id',?1,'$.updated_at',?2)
             WHERE id=?3 AND session_id=?4 AND json_extract(snapshot_json,'$.active_run_id') IS NULL
                AND json_extract(snapshot_json,'$.execution_epoch')>=?5",
            params![self.id,req.now,dev,self.session,epoch]
        )?!=1{return Err(conflict("The development permit changed."));}
        Ok(())
    }

    fn settle(&self, db: &Connection, req: &Call) -> Result<()> {
        let dev = field(&self.config, "development_id")?;
        if db.execute(
            "UPDATE zeek_development_executions SET status='settled'
             WHERE run_id=? AND development_id=? AND status IN ('queued','active')",
            params![self.id, dev],
        )? != 1
        {
            return Err(malformed());
        }
        let pending:bool=db.prepare_cached(
            "SELECT 1 FROM zeek_development_executions WHERE development_id=? AND status IN ('active','queued')"
        )?.exists([dev])?;
        let status = if pending {
            "open"
        } else if self.status == Status::Succeeded {
            "completed"
        } else {
            "paused"
        };
        db.execute(
            "UPDATE zeek_developments SET status=?1,revision=revision+1,snapshot_json=json_set(snapshot_json,
               '$.revision',revision+1,'$.active_run_id',NULL,'$.status',?1,'$.updated_at',?2,
               '$.completed_at',iif(?1='completed',?2,NULL))
             WHERE id=?3 AND session_id=?4 AND (json_extract(snapshot_json,'$.active_run_id') IS NULL
               OR json_extract(snapshot_json,'$.active_run_id')=?5)",
            params![status,req.now,dev,self.session,self.id]
        )?;
        Ok(())
    }
}

/// Settlement checks the exact immutable owner and activated limit, including
/// a live assignment. A revoked capability prevents new effects but does not
/// erase the receipt for an operation already in flight.
pub(crate) fn owns_receipt(db: &Connection, req: &Call, lease: &Lease) -> Result<bool> {
    let run = Run::leased(db, req, lease)?;
    Ok(run.snapshot["config_digest"] == lease.run["config_digest"]
        && run.snapshot["execution_limit"] == lease.run["execution_limit"]
        && db
            .prepare_cached(
                "SELECT 1 FROM zeek_runs r JOIN zeek_sessions s ON s.id=r.slot_session_id
                 WHERE r.id=? AND r.session_id=s.id AND s.active_run_id=r.id",
            )?
            .exists([&run.id])?)
}

pub fn validate_lease(db: &Connection, req: &Call, lease: &Lease) -> Result<Value> {
    let run = Run::leased(db, req, lease)?;
    run.current_authority(db)?;
    Ok(run.snapshot)
}

/// Re-read ceilings for catalog filtering or narrowing a child grant. Execution
/// still needs a transactional lease, effect identity and permission revision.
pub fn live_permission(db: &Connection, lease: &Lease) -> Result<PermissionLevel> {
    let epoch: String = db
        .prepare_cached("SELECT epoch FROM native_profile WHERE id=1")?
        .query_row([], |r| r.get(0))?;
    let current = Run::owned(db, &epoch, lease)?;
    current.current_authority(db)?;
    Ok(current.permission)
}

pub fn effective_permission(db: &Connection, req: &Call, lease: &Lease) -> Result<PermissionLevel> {
    let run = Run::leased(db, req, lease)?;
    run.current_authority(db)?;
    Ok(run.permission)
}

/// A user answer belongs to an existing question. Steering invalidates
/// unstarted proposals, without revoking an already owned receipt.
pub fn proposal_access(
    db: &Connection,
    req: &Call,
    lease: &Lease,
) -> Result<(PermissionLevel, bool)> {
    let run = Run::leased(db, req, lease)?;
    run.current_authority(db)?;
    let pending = run.snapshot["pending_input_ids"]
        .as_array()
        .ok_or_else(malformed)?;
    let steered = !pending.is_empty()
        && super::inputs::pending(db, &run)?.iter().any(|input| {
            input["kind"] == "steer" && input["expected_generation"] == run.generation
        });
    Ok((run.permission, steered))
}

/// A suspended step or reconciled receipt must still reach its owner. This
/// selects the existing delivery path only. Each handler validates the exact
/// request and its seal, and new permits still require current user input.
pub fn continuing_proposal(db: &Connection, lease: &Lease, actor: &str, key: &str) -> Result<bool> {
    use crate::effects::{self, Owner};
    if db.prepare_cached(
        "SELECT 1 FROM zeek_workflow_runs WHERE run_id=?1 AND generation=?2 AND inline_seal IS NOT NULL
           AND json_extract(control_json,'$.inline.parent')=?3 AND json_extract(control_json,'$.inline.key')=?4
         UNION ALL SELECT 1 FROM zeek_workflow_receipts
           WHERE run_id=?1 AND generation=?2 AND parent_id=?3 AND actor_key=?4"
    )?.exists(params![lease.run_id, lease.generation, actor, key])? {
        return Ok(true);
    }
    let edit = effects::edits::replacement(db, &lease.run_id, lease.generation, actor, key, None)?;
    let key = edit.as_ref().map_or(key, |edit| edit.key.as_str());
    let Some(op) = effects::registered(db, Owner::Run(lease), key)? else {
        return Ok(false);
    };
    if op["generation"] != lease.generation || op["invocation_id"] != actor {
        return Ok(false);
    }
    match op["normalized_action"]["kind"].as_str() {
        Some("external_file") if op["status"] == "succeeded" => Ok(db
            .prepare_cached("SELECT 1 FROM zeek_operation_resolutions WHERE operation_id=?")?
            .exists([op["id"].as_str()])?),
        Some("mcp_tool") => Ok(effects::mcp::History::load(db, lease, key, actor)?
            .previous
            .is_some_and(|round| {
                round["result"]["reconciled"] == true && round["result"]["input_required"] == false
            })),
        _ => Ok(false),
    }
}
