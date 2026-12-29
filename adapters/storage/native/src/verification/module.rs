//! A module's receipts are disjoint from the run-wide review ledger. Binding
//! and host provenance checks are shared with the primary evidence path.
use super::{conflict, evidence::Trusted, field};
use crate::Result;
use rusqlite::{Connection, params};

pub(super) fn bind(db: &Connection, proof: &Trusted) -> Result<()> {
    let actor = &proof.actor.invocation_id;
    let id = field(&proof.operation, "id")?;
    if db.execute(
        "INSERT INTO zeek_module_evidence(operation_id,invocation_id,record_digest)
          VALUES(?,?,?) ON CONFLICT(operation_id) DO NOTHING",
        params![id, actor, proof.hash],
    )? == 0
    {
        if !db
            .prepare_cached(
                "SELECT 1 FROM zeek_module_evidence
             WHERE operation_id=? AND invocation_id=? AND record_digest=?",
            )?
            .exists(params![id, actor, proof.hash])?
        {
            return Err(conflict());
        }
        return Ok(());
    }
    for key in proof.artifacts.keys() {
        db.execute(
            "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
            VALUES('artifact',?,'operation',?,'Module verification evidence')",
            [key, id],
        )?;
    }
    Ok(())
}

use super::{FrozenReview, Materialized, ReviewRequest, digest, evidence};
use crate::{
    Call, Store,
    execution::{self, Lease},
};
use serde_json::{Value, json};
use zeekagent_delegation::deliveries::CheckStatus;
use zeekagent_verification::{FileVersion, Manifest, Status};

pub struct Frozen {
    review: FrozenReview,
    command: Option<Value>,
    receipts: Vec<Value>,
}

pub struct Observed {
    key: String,
    command: Option<Value>,
    receipts: Vec<Value>,
    work: Materialized,
}

pub struct Evaluation {
    key: String,
    receipts: Vec<Value>,
    status: CheckStatus,
    report: Option<Value>,
}

impl Evaluation {
    pub(crate) fn matches(&self, input: &Frozen) -> bool {
        self.key == input.review.key
    }
    pub(crate) fn into_parts(self) -> (CheckStatus, Option<Value>, Vec<Value>) {
        (self.status, self.report, self.receipts)
    }
}

pub(crate) fn prepare(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    actor: &str,
    data: &Value,
) -> Result<Frozen> {
    let (scope, strategy, input) = super::prepare::scope(db, req, lease)?;
    let developer = evidence::actor(db, lease, field(data, "parent")?, false)?;
    let observer = evidence::actor(db, lease, actor, true)?;
    if !observer.independent_of(&developer) {
        return Err(conflict());
    }
    let mut journal = db.prepare_cached(
        "SELECT e.ordinal,e.operation_id,e.record_digest FROM zeek_module_evidence e
          WHERE e.invocation_id=? ORDER BY e.ordinal",
    )?;
    let mut rows = journal.query([actor])?;
    let mut receipts = vec![];
    let mut records = vec![];
    while let Some(row) = rows.next()? {
        let id: String = row.get(1)?;
        let mut proof = evidence::trusted(db, lease, &id, scope.permission_revision, true)?;
        if proof.hash!=row.get::<_,String>(2)?||proof.actor!=observer
            || !db.prepare_cached(
              "SELECT 1 FROM zeek_effect_permits p JOIN zeek_attempts a ON a.id=p.attempt_id
               WHERE p.operation_id=? AND p.invocation_id=? AND a.invocation_id=? AND a.kind='tool'
                AND a.status IN ('succeeded','failed') AND json_extract(a.snapshot_json,'$.status')=a.status")?
              .exists(params![id,actor,actor])?{
            return Err(conflict());
        }
        proof.sequence = row.get(0)?;
        if receipts.len() >= 256 {
            return Err(conflict());
        }
        receipts.push(json!({"operation_id":id,"digest":proof.hash,"process_id":proof.operation["result"]["process_id"]}));
        records.push(proof);
    }
    let image = &data["snapshot"];
    let mut closed = Manifest::default();
    let files = image["files"].as_object().ok_or_else(conflict)?;
    for (path, version) in files {
        let mut piece = path.as_str();
        while let Some((folder, _)) = piece.rsplit_once('/') {
            closed.directories.insert(folder.to_owned());
            piece = folder;
        }
        let validated: FileVersion = serde_json::from_value(version.clone())?;
        closed.files.insert(path.clone(), validated);
    }
    let metadata = &data["capture"];
    let id = field(metadata, "snapshot_id")?;
    execution::verify_current_capture(db, req, crate::effects::Owner::Run(lease), id)?;
    let mut request = ReviewRequest {
        invocation_id: actor.into(),
        snapshot_id: id.to_owned(),
        environment_digest: field(metadata, "environment_digest")?.into(),
        policy_digest: field(metadata, "policy_digest")?.into(),
        capture_digest: field(metadata, "capture_digest")?.into(),
        readable: closed.files.keys().cloned().collect(),
        requirements: serde_json::from_value(data["requirements"].clone())?,
    };
    if let Some(candidate) = image["source_task_id"].as_str() {
        let target = execution::capture_target(
            db,
            req,
            crate::effects::Owner::Run(lease),
            execution::CaptureStage::Current,
        )?;
        let scope = crate::delegations::constraints(db, lease)?
            .restrict(Default::default())
            .map_err(|_| conflict())?;
        let paths = closed
            .files
            .keys()
            .map(|name| zeekagent_security::PathTarget::file(name).map_err(|_| conflict()))
            .collect::<Result<Vec<_>>>()?;
        let bound = scope
            .clone()
            .restrict_read(paths)
            .restrict_write(vec![], vec![]);
        request.capture_digest =
            execution::input_digest::capture(&target, &scope, Some((candidate, &bound)));
        request.policy_digest =
            execution::input_digest::policy(&target, &scope, Some((candidate, &bound)), lease);
    }
    if request.requirements.owner != scope.workspace_id
        || !request.requirements.complete_originals()
    {
        return Err(conflict());
    }
    let key = digest(&json!([
        req.epoch,
        lease.token,
        scope,
        input,
        developer,
        observer,
        data,
        receipts
    ]));
    let review = FrozenReview {
        follow_up: None,
        infer_entry: false,
        project: Default::default(),
        abbreviate: super::abbreviations(lease),
        epoch: req.epoch.clone(),
        key,
        input_revision: input,
        request,
        developer,
        observer,
        scope,
        strategy,
        metadata: Value::Null,
        changes: json!({"files":[]}),
        removal_sources: Default::default(),
        evidence: records,
        failures: Default::default(),
        closed_manifest: Some(closed),
    };
    Ok(Frozen {
        review,
        receipts,
        command: (data["rule"]["executor"] == "command").then(|| data["command"].clone()),
    })
}

impl Frozen {
    pub async fn inspect(self, store: &Store) -> Result<Observed> {
        let key = self.review.key.clone();
        Ok(Observed {
            key,
            command: self.command,
            receipts: self.receipts,
            work: self.review.inspect(store).await?,
        })
    }
}

/// Reopen the immutable evidence identity when approving bytes or sealing
/// the parent. Missing operations, permissions and retained artifacts must
/// not turn an earlier assessment into an unconditional pass.
pub(crate) fn retained(
    db: &Connection,
    run: &str,
    generation: i64,
    check: &zeekagent_delegation::deliveries::Check,
) -> Result<bool> {
    let Some(id) = check.task_id.as_deref() else {
        return Ok(false);
    };
    if check.receipts.is_empty() || check.run_id != run {
        return Ok(false);
    }
    let mut q=db.prepare_cached(
       "SELECT e.operation_id,e.record_digest,p.snapshot_json
          FROM zeek_module_evidence e
          JOIN zeek_module_reviews r ON e.invocation_id=r.invocation_id AND r.status='passed'
          JOIN zeek_invocations i ON i.id=r.invocation_id AND i.run_id=r.run_id
             AND i.generation=r.generation AND i.status='succeeded'
          JOIN zeek_operations o ON o.id=e.operation_id AND o.run_id=r.run_id AND o.generation=r.generation
             AND o.status IN ('succeeded','failed')
          JOIN zeek_effect_permits h ON h.operation_id=o.id AND h.invocation_id=i.id AND h.read_only=1
             AND h.permission_revision=r.permission_revision
             AND h.native_digest=json_extract(o.snapshot_json,'$.normalized_action.request_digest')
          JOIN zeek_attempts a ON a.id=h.attempt_id AND a.run_id=r.run_id AND a.invocation_id=i.id
             AND a.kind='tool' AND a.status IN ('succeeded','failed')
             AND a.status=json_extract(a.snapshot_json,'$.status')
          LEFT JOIN zeek_processes p ON p.id=json_extract(o.snapshot_json,'$.result.process_id')
             AND p.operation_id=o.id AND p.run_id=o.run_id AND p.status IN('exited','failed')
          WHERE r.invocation_id=? AND r.run_id=? AND r.generation=? AND r.fingerprint=? AND r.result_digest=?
          ORDER BY e.ordinal")?;
    let actor = zeekagent_verification::Actor {
        actor_id: id.to_owned(),
        invocation_id: id.to_owned(),
        role: zeekagent_verification::Role::Reviewer,
        read_only: true,
    };
    let mut rows = q.query(params![
        id,
        run,
        generation,
        check.fingerprint,
        digest(&json!(check))
    ])?;
    for item in &check.receipts {
        let Some(row) = rows.next()? else {
            return Ok(false);
        };
        let key: String = row.get(0)?;
        let expected: String = row.get(1)?;
        if item["operation_id"] != key || item["digest"] != expected {
            return Ok(false);
        }
        let op = crate::effects::get(db, &key)?;
        let process = row
            .get::<_, Option<String>>(2)?
            .map(|s| serde_json::from_str::<Value>(&s))
            .transpose()?
            .unwrap_or(Value::Null);
        if process["id"] != item["process_id"] || op["result"]["process_id"] != item["process_id"] {
            return Ok(false);
        }
        let mut artifacts = std::collections::BTreeMap::new();
        for key in evidence::artifact_ids(&op["result"], field(&op["normalized_action"], "tool")?)?
        {
            artifacts.insert(key.clone(), crate::artifacts::get(db, &key)?);
        }
        if digest(&json!(["observed/1", op, process, actor, artifacts])) != expected {
            return Ok(false);
        }
    }
    Ok(rows.next()?.is_none())
}
impl Observed {
    pub fn evidence(&self) -> &Materialized {
        &self.work
    }
    /// A command result comes exclusively from the exact host-issued process,
    /// never from the report or a matching string in the command output.
    pub fn decide(self, report: Value) -> Result<Evaluation> {
        let result = if let Some(command) = self.command {
            let (status, summary) = self.work.module_command(&command);
            let summary = json!({"summary":summary,"status":status,"process_ids":self.receipts.iter()
               .filter_map(|r|r["process_id"].as_str()).collect::<Vec<_>>(),"findings":[],
               "dependency_paths":self.work.plan().readable,"affected_paths":[],"acceptance_items":[]});
            (status, Some(summary))
        } else {
            let assessed = self.work.evaluate(report)?;
            let result = assessed.assessment();
            let status = match result.status {
                Status::Passed if !self.receipts.is_empty() => CheckStatus::Passed,
                Status::Failed => CheckStatus::Failed,
                _ => CheckStatus::Blocked,
            };
            let mut normalized = result.original_report.clone();
            if status != CheckStatus::Passed && normalized["status"] == "passed" {
                normalized["status"] = json!(status);
                normalized["summary"] = json!("The submitted evidence did not verify this scope.");
            }
            (status, Some(normalized))
        };
        let (status, report) = result;
        Ok(Evaluation {
            key: self.key,
            status,
            receipts: self.receipts,
            report,
        })
    }
}
