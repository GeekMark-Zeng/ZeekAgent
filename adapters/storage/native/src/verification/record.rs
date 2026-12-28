//! The immutable assessment, follow-up choice and retained evidence share a
//! revision. A subsequent re-read cannot consume another repair or reviewer.
use super::{Decision, Evaluated, Next, conflict, current, digest, evidence, field, prepare};
use crate::{
    Call, Error, Result,
    execution::{self, InvocationSpec, Lease, Registered},
    new_id,
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_verification::{Attempt, ReviewHistory, Role, Status, decide_review};

fn checked(raw: String, hash: String) -> Result<Value> {
    let row: Value = serde_json::from_str(&raw)?;
    if digest(&row) != hash {
        return Err(conflict());
    }
    Ok(row)
}

fn history(
    db: &Connection,
    lease: &Lease,
    revision: u64,
    source: &Value,
) -> Result<(ReviewHistory, bool)> {
    let mut history = ReviewHistory::default();
    let mut compatible = source["project_policy"].is_null();
    let mut query=db.prepare_cached(
        "SELECT v.document_json,v.document_digest FROM zeek_verification_reviews v
         JOIN zeek_invocations i ON v.invocation_id=i.id AND i.run_id=v.run_id AND i.generation=v.generation
         WHERE v.run_id=? AND v.generation=? AND v.input_revision=? AND i.status='succeeded'
           AND json_extract(v.document_json,'$.attempt.actor.role') IN ('reviewer','final_reviewer')
         ORDER BY v.ordinal"
    )?;
    for row in query.query_map(params![lease.run_id, lease.generation, revision], |r| {
        Ok((r.get(0)?, r.get(1)?))
    })? {
        let (raw, digest) = row?;
        let doc = checked(raw, digest)?;
        compatible &= [
            "parent",
            "requirement_key",
            "environment_digest",
            "project_policy",
        ]
        .iter()
        .all(|key| doc[*key] == source[*key]);
        history
            .attempts
            .push(serde_json::from_value(doc["attempt"].clone())?);
    }
    let mut query = db.prepare_cached(
        "SELECT action,operation_key FROM zeek_verification_admissions
         WHERE run_id=? AND generation=? AND input_revision=?",
    )?;
    for item in query.query_map(params![lease.run_id, lease.generation, revision], |r| {
        Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
    })? {
        let (op, key) = item?;
        if !matches!(op.as_str(), "independent_review" | "final_read_only_review") {
            history.read_only_followups.insert(key);
        }
    }
    Ok((history, compatible))
}

/// Carry a submission through its own admitted review chain only. Capturing
/// the identical bytes twice issues different snapshot IDs, so compare the
/// frozen manifest and the complete authority and assignment instead.
fn follows_source(db: &Connection, doc: &Value, source: &Value) -> Result<bool> {
    if !source["submission_digest"].is_string()
        || ![
            "run_id",
            "input_revision",
            "parent",
            "requirement_key",
            "project_policy",
            "environment_digest",
            "snapshot_digest",
            "changes_revision",
        ]
        .iter()
        .all(|key| doc[*key] == source[*key])
        || !["scope", "capture_digest", "policy_digest"]
            .iter()
            .all(|key| doc["attempt"][*key] == source["attempt"][*key])
    {
        return Ok(false);
    }
    let decision = &source["decision"];
    Ok(db
        .prepare_cached(
            "SELECT 1 FROM zeek_verification_admissions WHERE run_id=? AND generation=?
         AND input_revision=? AND source_id=? AND invocation_id=? AND action=? AND operation_key=?",
        )?
        .exists(params![
            field(doc, "run_id")?,
            doc["attempt"]["scope"]["generation"].as_i64(),
            doc["input_revision"].as_u64(),
            field(source, "id")?,
            field(&doc["observed_by"], "invocation_id")?,
            field(decision, "next")?,
            field(decision, "operation_key")?
        ])?)
}

impl Evaluated {
    /// Do not spend a reference-only step when the current workspace would
    /// prohibit the supplement. Record and admission check these fences again.
    pub fn shared_check(
        &self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
    ) -> Result<Option<zeekagent_verification::SharedCheck>> {
        let frozen = prepare(db, req, lease, &self.request)?;
        if frozen.key != self.admission || frozen.input_revision != self.revision {
            return Err(conflict());
        }
        let repairs = super::effective::Repairs::load(db, lease)?;
        if !repairs.available() || frozen.project.fingerprint.is_some() {
            return Ok(None);
        }
        let (mut prior, _) = history(db, lease, self.revision, &Value::Null)?;
        prior.repairs = repairs.spent;
        let Some(offer) =
            zeekagent_verification::shared_check(&self.plan, &self.assessment, &prior)
        else {
            return Ok(None);
        };
        let parent = &self.plan.developer.invocation_id;
        Ok(
            super::readiness::can_supplement(db, req, lease, parent, offer.path())?
                .then_some(offer),
        )
    }
}

pub fn record(db: &Connection, req: &Call, lease: &Lease, review: &Evaluated) -> Result<Decision> {
    let plan = &review.plan;
    let result = &review.assessment;
    let frozen = prepare(db, req, lease, &review.request)?;
    if frozen.key != review.admission
        || frozen.input_revision != review.revision
        || !result.matches(plan)
        || frozen.scope != plan.scope
        || frozen.observer != plan.observer
    {
        return Err(conflict());
    }
    let prior = current(db, &lease.run_id)?;
    if prior.is_none() && !lease.run["execution_limit"].is_null() {
        let count = frozen.changes["files"].as_array().map_or(0, Vec::len);
        crate::hyper::milestone(db, req, lease, "checking", count)?;
    }
    if let Some(doc) = &prior
        && doc["version"] == result.version
    {
        return Ok(serde_json::from_value(doc["decision"].clone())?);
    }
    // Recheck the original admission above, then persist the resolved plan's
    // one additional constraint as part of the immutable assignment. The
    // caller cannot nominate a file via a proposed report or refresh its id.
    let mut assignment = review.request.requirements.clone();
    if frozen.infer_entry {
        assignment.cli_entry.clone_from(&plan.cli_entry);
    } else if assignment.cli_entry != plan.cli_entry {
        return Err(conflict());
    }
    let requirements = digest(&json!(assignment));
    let source = json!({
        "parent":plan.developer,"requirement_key":requirements,
        "environment_digest":plan.snapshot.environment_digest,"project_policy":frozen.project.fingerprint,
    });
    let (mut histories, compatible) = history(db, lease, review.revision, &source)?;
    let repairs = super::effective::Repairs::load(db, lease)?;
    histories.repairs = repairs.spent;
    let mut decision = decide_review(plan, result, &histories);
    repairs.constrain(&mut decision);
    frozen.project.constrain(&mut decision, plan, result);
    // A reviewer cannot resolve the user's pending write boundary. Keep the
    // blocked assessment and leave existing work and real evidence reviewable.
    if result.status == Status::Blocked
        && plan.observer.role == Role::Developer
        && lease.run["execution_limit"].is_object()
        && plan.requires_process
        && result.items.is_empty()
        && plan.changed_paths.is_empty()
        && plan.snapshot.manifest.files.is_empty()
    {
        let scope = crate::delegations::constraints(db, lease)?;
        if !scope.question.is_empty() && scope.question_sequence == scope.sequence {
            decision.preserve();
        }
    }
    if let Some(target) = &decision.test_only
        && (!compatible
            || !super::readiness::can_supplement(
                db,
                req,
                lease,
                &plan.developer.invocation_id,
                &target.path,
            )?)
    {
        decision.preserve();
    }
    if result.status == Status::Passed && decision.next != Next::Complete {
        return Err(conflict());
    }
    let revision = &result.version;
    let round = prior
        .as_ref()
        .and_then(|v| v["round"].as_u64())
        .unwrap_or(0)
        .checked_add(1)
        .ok_or_else(conflict)?;
    let id = new_id("review");
    let actor = &plan.observer;
    let snap = &plan.snapshot;
    let attempt = Attempt {
        actor: actor.clone(),
        scope: plan.scope.clone(),
        snapshot_digest: snap.manifest.digest(),
        policy_digest: snap.policy_digest.clone(),
        capture_digest: snap.capture_digest.clone(),
        evidence_version: result.evidence_version.clone(),
    };
    if matches!(
        decision.next,
        Next::IndependentReview
            | Next::FinalReadOnlyReview
            | Next::CorrectHarness
            | Next::CollectReferences
            | Next::CheckMissing
    ) {
        // Charge every completed reviewer, even if a policy change now
        // prevents that reviewer from qualifying as a closing source.
        let attempts = histories
            .attempts
            .iter()
            .map(|a| &a.actor)
            .chain(std::iter::once(actor))
            .filter(|a| a.role != Role::Developer)
            .map(|a| &a.invocation_id)
            .collect::<std::collections::BTreeSet<_>>()
            .len();
        let allowed = if decision.next == Next::FinalReadOnlyReview {
            compatible
                && attempts == 2
                && repairs.automatic
                && super::prepare::closing_allowed(lease, &frozen.changes)
        } else {
            attempts < 2
                && actor.role != Role::FinalReviewer
                && !histories
                    .attempts
                    .iter()
                    .any(|a| a.actor.role == Role::FinalReviewer)
                && !(actor.role != Role::Developer
                    && plan.strategy == zeekagent_verification::Strategy::Goal
                    && decision.next == Next::IndependentReview)
        };
        if !allowed {
            decision.next = Next::Preserve;
        }
    }
    let mut checkpoint = result.original_report.clone();
    checkpoint["status"] = json!(match result.status {
        Status::Passed => "passed",
        Status::Failed => "failed",
        _ => "blocked",
    });
    let items = result
        .items
        .iter()
        .map(|item| {
            let status = match item.status {
                Status::Passed => "passed",
                Status::Failed => "failed",
                _ => "blocked",
            };
            let mut summary = json!({"status":status,"requirement":item.requirement,"evidence":item.evidence,
            "criterion_id":item.criterion_id,"coverage_id":item.coverage_id,"obligation_id":item.obligation_id,
            "issues":item.issues,
            "dependency_paths":item.dependency_paths,"process_ids":item.process_ids});
            if !item.removed_paths.is_empty() {
                summary["removed_paths"] = json!(item.removed_paths);
            }
            summary
        })
        .collect::<Vec<_>>();
    checkpoint["acceptance_items"] = json!(items);
    checkpoint["issues"] = json!(result.issues);
    checkpoint["repair_count"] = json!(histories.repairs);
    let export = result.markdown(plan, revision).ok();
    let exportable = export.is_some();
    let (watermark, evidence_count) = evidence::watermark(
        db,
        &lease.run_id,
        lease.generation,
        review.revision,
        plan.scope.permission_revision,
    )?;
    let mut doc = json!({
        "id":id,"version":revision,"round":round,"run_id":lease.run_id,"input_revision":review.revision,
        "evidence_watermark":watermark,"evidence_count":evidence_count,
        "project_policy":frozen.project.fingerprint,
        "project_checks":frozen.project.selected,
        "requirement_key":requirements,
        "regression_obligations":plan.regression_obligations(),
        "requirements":assignment,
        "attempt":attempt,"observed_by":actor,"parent":plan.developer,
        "snapshot_id":snap.snapshot_id,"snapshot_digest":attempt.snapshot_digest,
        "environment_digest":snap.environment_digest,
        "status":result.status,"harness_only":result.harness_only,"receipt":result,
        "checkpoint":if exportable { checkpoint }else{
            json!({"status":"blocked","acceptance_items":[],"issues":result.reasons()})
        },
        "decision":decision,"markdown":export,
        "changes_revision":frozen.changes["revision"],"recorded_at":req.now
    });
    if let Some(submitted) = &review.submission_digest {
        doc["submission_digest"] = json!(submitted);
    } else if let Some(previous) = &prior
        && follows_source(db, &doc, previous)?
    {
        doc["submission_digest"] = previous["submission_digest"].clone();
    }
    let raw = serde_json::to_string(&doc)?;
    if raw.len() > 16 * 1024 * 1024 {
        return Err(Error::new(
            413,
            "payload_too_large",
            "The review exceeds the storage limit.",
        ));
    }
    db.execute(
        "INSERT INTO zeek_verification_reviews(id,run_id,generation,input_revision,working_copy_id,
         permission_revision,policy_revision,invocation_id,snapshot_id,version,evidence_version,document_digest,
         document_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        params![id,lease.run_id,lease.generation,review.revision,plan.scope.working_copy_id,
            plan.scope.permission_revision,plan.scope.policy_revision,actor.invocation_id,snap.snapshot_id,
            revision,result.evidence_version,digest(&doc),raw,req.now])?;
    db.execute(
        "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
         VALUES('snapshot',?,'review',?,'Verification snapshot')",
        [&snap.snapshot_id, &id],
    )?;
    Ok(decision)
}

pub fn latest_decision(db: &Connection, run_id: &str) -> Result<Option<(String, Decision)>> {
    current(db, run_id)?
        .map(|doc| {
            Ok((
                field(&doc, "version")?.to_owned(),
                serde_json::from_value(doc["decision"].clone())?,
            ))
        })
        .transpose()
}

pub(super) fn publishable(db: &Connection, doc: &Value) -> Result<bool> {
    let run_id = field(doc, "run_id")?;
    if doc["changes_revision"] != execution::recorded_changes(db, run_id)?["revision"]
        || !evidence::matches_watermark(db, doc)?
    {
        return Ok(false);
    }
    crate::effects::ensure_settled(db, Some(run_id), None)?;
    Ok(true)
}

fn publication(db: &Connection, run_id: &str, version: &str) -> Result<Value> {
    let doc = current(db, run_id)?.ok_or_else(Error::missing)?;
    if doc["version"] != version || !publishable(db, &doc)? {
        return Err(conflict());
    }
    Ok(doc)
}

pub fn require_pass(db: &Connection, run_id: &str, version: &str) -> Result<()> {
    passed_document(db, run_id, version).map(|_| ())
}

pub(crate) fn passed_document(db: &Connection, run_id: &str, version: &str) -> Result<Value> {
    let doc = publication(db, run_id, version)?;
    confirm_pass(&doc)?;
    Ok(doc)
}

pub(super) fn confirm_pass(doc: &Value) -> Result<()> {
    if doc["status"] != "passed"
        || doc["decision"]["next"] != "complete"
        || doc["checkpoint"]["status"] != "passed"
        || doc["receipt"]["version"] != field(doc, "version")?
        || !doc["markdown"].is_string()
    {
        return Err(conflict());
    }
    Ok(())
}

pub fn markdown(db: &Connection, run_id: &str, version: &str) -> Result<String> {
    let doc = publication(db, run_id, version)?;
    Ok(field(&doc, "markdown")?.to_owned())
}

fn next(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    parent: &str,
) -> Result<(Value, Decision, u64)> {
    let (scope, _, input) = super::prepare::scope(db, req, lease)?;
    let doc = current(db, &lease.run_id)?.ok_or_else(conflict)?;
    if doc["parent"]["invocation_id"] != parent
        || doc["attempt"]["scope"] != json!(scope)
        || doc["changes_revision"] != execution::recorded_changes(db, &lease.run_id)?["revision"]
    {
        return Err(conflict());
    }
    let decision = serde_json::from_value(doc["decision"].clone())?;
    Ok((doc, decision, input))
}

fn admit(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    doc: &Value,
    decision: &Decision,
    actor: Option<&str>,
) -> Result<bool> {
    let action = serde_json::to_value(decision.next)?;
    let id = field(doc, "id")?;
    let input = doc["input_revision"].as_u64().ok_or_else(conflict)?;
    let action = action.as_str().ok_or_else(conflict)?;
    if db.execute("INSERT INTO zeek_verification_admissions(run_id,generation,input_revision,action,operation_key,
        source_id,invocation_id,created_at) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT DO NOTHING",
        params![lease.run_id,lease.generation,input,action,decision.operation_key,id,actor,req.now])?==1{
        if !lease.run["execution_limit"].is_null(){
            let fixing=decision.next==Next::RepairProduct;
            let report=&doc["checkpoint"];
            let count=if fixing && decision.test_only.is_none(){
                report["findings"].as_array().into_iter().flatten()
                    .filter(|item|item.as_str().is_some_and(|s|!s.trim().is_empty())).count()
            }else if report["status"]=="blocked"{
                report["acceptance_items"].as_array().into_iter().flatten().filter(|v|v["status"]=="blocked").count()
            }else{0};
            crate::hyper::milestone(db,req,lease,if fixing{"repairing"}else{"rechecking"},count)?;
        }
        return Ok(true)
    }
    if !db.prepare_cached("SELECT 1 FROM zeek_verification_admissions WHERE run_id=? AND generation=?
        AND input_revision=? AND action=? AND operation_key=? AND source_id=? AND invocation_id IS ?")?
        .exists(params![lease.run_id,lease.generation,input,action,decision.operation_key,id,actor])? {
        return Err(conflict())
    }
    Ok(false)
}

/// Called only for an actual, authorized source repair. A repeated decision
/// carries no second opportunity to spend a repair on the same evidence.
pub fn admit_repair(db: &Connection, req: &Call, lease: &Lease, parent: &str) -> Result<bool> {
    let (doc, decision, _) = next(db, req, lease, parent)?;
    if decision.next != Next::RepairProduct
        || !decision.consumes_repair
        || decision.read_only
        || doc["parent"]["read_only"] != false
        || execution::effective_permission(db, req, lease)?
            == zeekagent_security::PermissionLevel::WorkspaceReadonly
    {
        return Err(conflict());
    }
    let repairs = super::effective::Repairs::load(db, lease)?;
    let correct_source = match &decision.test_only {
        Some(_) => doc["status"] == "blocked" && doc["observed_by"]["role"] == "reviewer",
        None => doc["status"] == "failed",
    };
    if !correct_source
        || !repairs.available()
        || doc["requirements"]["automatic"] != true
        || doc["requirements"]["max_repairs"]
            .as_u64()
            .is_none_or(|n| n <= u64::from(repairs.spent))
    {
        return Ok(false);
    }
    if let Some(target) = &decision.test_only
        && !super::readiness::can_supplement(db, req, lease, parent, &target.path)?
    {
        return Ok(false);
    }
    admit(db, req, lease, &doc, &decision, None)
}

/// Open a command_check child only from a durable decision. An existing
/// worker, lost reply or recovery maps to one execution key and one owner.
pub fn review_admission(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    parent: &str,
) -> Result<Registered> {
    let (doc, decision, input) = next(db, req, lease, parent)?;
    let closing = decision.next == Next::FinalReadOnlyReview;
    let agent = if closing {
        evidence::CLOSING
    } else {
        evidence::INDEPENDENT
    };
    if !decision.read_only
        || !matches!(
            decision.next,
            Next::IndependentReview
                | Next::FinalReadOnlyReview
                | Next::CollectReferences
                | Next::CheckMissing
                | Next::CorrectHarness
        )
    {
        return Err(conflict());
    }
    let previous: Option<String> = db
        .prepare_cached(
            "SELECT invocation_id FROM zeek_verification_admissions WHERE source_id=? AND run_id=?
         AND generation=? AND input_revision=?",
        )?
        .query_row(
            params![field(&doc, "id")?, lease.run_id, lease.generation, input],
            |r| r.get(0),
        )
        .optional()?;
    if let Some(id) = previous {
        let snapshot = execution::get_invocation(db, &id)?;
        if snapshot["parent_id"] != parent
            || snapshot["run_id"] != lease.run_id
            || snapshot["generation"] != lease.generation
            || snapshot["kind"] != "command_check"
            || snapshot["agent_ref"] != agent
        {
            return Err(conflict());
        }
        return Ok(Registered {
            snapshot,
            created: false,
        });
    }
    let (attempts, compatible) = history(db, lease, input, &doc)?;
    let ordinary = attempts
        .attempts
        .iter()
        .filter(|a| a.actor.role == Role::Reviewer)
        .map(|a| &a.actor.invocation_id)
        .collect::<std::collections::BTreeSet<_>>();
    if attempts
        .attempts
        .iter()
        .any(|a| a.actor.role == Role::FinalReviewer)
        || closing && (ordinary.len() != 2 || !compatible)
        || !closing && ordinary.len() >= 2
    {
        return Err(conflict());
    }
    let key = format!(
        "verify/{}/{}/{:?}/{}",
        lease.generation, input, decision.next, decision.operation_key
    );
    let registered = execution::begin_invocation(
        db,
        req,
        lease,
        &InvocationSpec {
            execution_key: key,
            kind: "command_check".into(),
            agent_ref: Some(agent.into()),
            model_ref: Some(field(&lease.configuration, "model_ref")?.to_owned()),
            parent_id: Some(parent.into()),
            task_id: None,
            title: Some("Independent verification".into()),
        },
    )?;
    admit(
        db,
        req,
        lease,
        &doc,
        &decision,
        Some(field(&registered.snapshot, "id")?),
    )?;
    Ok(registered)
}
