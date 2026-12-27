//! A developer can refer to its own successful benchmark. No assessment,
//! reviewer admission, evidence submission or repair plan is created.
use super::{conflict, evidence, prepare, resolve, self_directed};
use crate::{
    Call, Error, Result, Store,
    execution::{self, Lease},
};
use rusqlite::Connection;
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};
use zeekagent_security::PermissionLevel;
use zeekagent_verification::{
    Actor, Measurement, Plan, Role, RunScope, Snapshot, Strategy, reuse_measurement,
};

pub struct CaptureScope {
    pub snapshot_id: String,
    pub environment_digest: String,
    pub policy_digest: String,
    pub capture_digest: String,
    pub readable: BTreeSet<String>,
}

pub struct DeveloperMeasurements {
    epoch: String,
    scope: RunScope,
    actor: Actor,
    original: BTreeMap<String, String>,
    capture: CaptureScope,
    metadata: Value,
    receipts: Vec<evidence::Trusted>,
}

impl DeveloperMeasurements {
    pub fn capture(
        db: &Connection,
        req: &Call,
        lease: &Lease,
        actor: &str,
        capture: CaptureScope,
    ) -> Result<Self> {
        let (scope, strategy, input) = prepare::scope(db, req, lease)?;
        if !self_directed(&lease.configuration) || strategy != Strategy::Standard {
            return Err(conflict());
        }
        let read_only =
            execution::effective_permission(db, req, lease)? == PermissionLevel::WorkspaceReadonly;
        let (_, owner) = prepare::validation_actor(db, lease, actor, read_only)?;
        if owner.role != Role::Developer {
            return Err(conflict());
        }
        let metadata = prepare::snapshot_metadata(db, req, lease, &scope, &capture.snapshot_id)?;
        let mut receipts = evidence::load(
            db,
            lease,
            input,
            scope.permission_revision,
            read_only,
            Some(actor),
        )?;
        receipts.retain(|p| p.operation["normalized_action"]["tool"] == "run_command");
        Ok(Self {
            epoch: req.epoch.clone(),
            original: prepare::original_messages(db, lease)?.into_iter().collect(),
            scope,
            actor: owner,
            capture,
            metadata,
            receipts,
        })
    }

    pub async fn find(
        self,
        store: &Store,
        args: &Value,
        paths: &[String],
        remeasure: Option<&str>,
    ) -> Result<Option<Measurement>> {
        if self.epoch != store.epoch() {
            return Err(conflict());
        }
        let dir = store.directory().to_owned();
        let args = args.clone();
        let paths = paths.to_vec();
        let remeasure = remeasure.map(str::to_owned);
        tokio::task::spawn_blocking(move || {
            // Reuse the same closed-input binding and explicit fresh-run checks
            // as Standard. This local projection never enters the report API.
            let plan = Plan {
                owner: self.scope.workspace_id.clone(),
                scope: self.scope,
                observer: self.actor.clone(),
                developer: self.actor,
                strategy: Strategy::Standard,
                isolated: true,
                automatic: true,
                snapshot: Snapshot {
                    manifest: resolve::manifest(&dir, &self.metadata["manifest"])?,
                    snapshot_id: self.capture.snapshot_id,
                    capture_digest: self.capture.capture_digest,
                    environment_digest: self.capture.environment_digest,
                    policy_digest: self.capture.policy_digest,
                },
                readable: self.capture.readable,
                original: self.original,
                requires_independent: false,
                requires_process: false,
                max_repairs: 0,
                changed_paths: BTreeSet::new(),
                previous_versions: BTreeMap::new(),
                passages: Vec::new(),
                criteria: Vec::new(),
                coverage: Vec::new(),
                cli_entry: None,
                post_recovery_write: BTreeSet::new(),
            };
            plan.validate().map_err(|_| conflict())?;
            let facts = resolve::receipt_facts(&dir, &plan, &self.receipts, BTreeSet::new())?;
            Ok(reuse_measurement(
                &plan,
                &facts,
                &args,
                &paths,
                &plan.snapshot.environment_digest,
                remeasure.as_deref(),
            ))
        })
        .await
        .map_err(|_| Error::unavailable())?
    }
}
