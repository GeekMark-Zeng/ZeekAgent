//! No database access here. Every read is addressed by a captured digest,
//! bounded before allocation and checked again by the immutable object store.
use super::{Assessment, FrozenReview, ReviewRequest, conflict, digest, evidence::Trusted, field};
use crate::{Error, Result, Store, artifacts::load_blob};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};
use std::path::Path;
use zeekagent_verification::{
    self as verify, ExecutionOutput, Facts, FileVersion, Manifest, Measurement, Plan,
    ProcessReceipt, ReadReceipt, Snapshot,
};

const OBJECT_LIMIT: u64 = 64 * 1024 * 1024;
const STREAM_LIMIT: u64 = 16 * 1024 * 1024;

fn load(dir: &Path, meta: &Value, limit: u64) -> Result<Vec<u8>> {
    load_blob(
        dir,
        field(meta, "digest")?,
        meta["byte_length"].as_u64().ok_or_else(conflict)?,
        limit,
    )
}

fn json(bytes: &[u8]) -> Result<Value> {
    let s = std::str::from_utf8(bytes).map_err(|_| conflict())?;
    zeekagent_domain::strict_json(s).map_err(|_| conflict())
}

pub(super) fn manifest(dir: &Path, referee: &Value) -> Result<Manifest> {
    let bytes = load(dir, referee, OBJECT_LIMIT)?;
    let input: Value = json(&bytes)?;
    if input["schema_version"] != 1 {
        return Err(conflict());
    }
    let mut result = Manifest {
        directories: serde_json::from_value(input["directories"].clone())?,
        ..Default::default()
    };
    for file in input["files"].as_array().ok_or_else(conflict)? {
        let path = field(file, "path")?;
        let version = FileVersion {
            digest: field(file, "digest")?.into(),
            byte_length: file["byte_length"].as_u64().ok_or_else(conflict)?,
            executable: file["executable"].as_bool().ok_or_else(conflict)?,
        };
        if result.files.insert(path.into(), version).is_some() {
            return Err(conflict());
        }
    }
    if result.digest() != referee["digest"] {
        return Err(conflict());
    }
    Ok(result)
}

fn stream(dir: &Path, record: &Trusted, kind: &str) -> Result<(String, String, bool)> {
    let result = &record.operation["result"];
    let id = field(result, &format!("{kind}_artifact_id"))?;
    let meta = record.artifacts.get(id).ok_or_else(conflict)?;
    let bytes = load(dir, meta, STREAM_LIMIT)?;
    if meta["origin"].get("stream").is_some_and(|s| s != kind) {
        return Err(conflict());
    }
    let complete = result[format!("{kind}_truncated")] == false
        && meta["origin"].get("complete").is_none_or(|v| *v == true);
    // A matching byte digest proves which stream was saved. It cannot turn
    // binary data or a lossy display string into an assertion about text.
    let digest = field(meta, "digest")?.into();
    Ok(match String::from_utf8(bytes) {
        Ok(text) => (text, digest, complete),
        Err(_) => (String::new(), digest, false),
    })
}

fn receipt_output(dir: &Path, record: &Trusted, success: bool) -> Result<ExecutionOutput> {
    let op = &record.operation;
    let result = &op["result"];
    if !success {
        return Ok(ExecutionOutput::Command {
            stdout: String::new(),
            stderr: String::new(),
            stdout_digest: String::new(),
            stderr_digest: String::new(),
            complete: false,
            launch_refs: Default::default(),
        });
    }
    if op["normalized_action"]["tool"] == "run_browser" {
        let id = field(result, "report_artifact_id")?;
        let bytes = load(
            dir,
            record.artifacts.get(id).ok_or_else(conflict)?,
            STREAM_LIMIT,
        )?;
        let report = json(&bytes)?;
        let mut artifact_digests = BTreeMap::new();
        for (key, meta) in &record.artifacts {
            if key != id {
                load(dir, meta, OBJECT_LIMIT)?;
                artifact_digests.insert(key.clone(), field(meta, "digest")?.to_owned());
            }
        }
        Ok(ExecutionOutput::Browser {
            report_digest: digest(&report),
            report,
            artifact_digests,
        })
    } else {
        let (stdout, stdout_digest, out) = stream(dir, record, "stdout")?;
        let (stderr, stderr_digest, err) = stream(dir, record, "stderr")?;
        let launch_refs = match result.get("launch_refs") {
            Some(refs) => serde_json::from_value(refs.clone())?,
            None => BTreeSet::new(),
        };
        Ok(ExecutionOutput::Command {
            stdout,
            stdout_digest,
            stderr,
            stderr_digest,
            complete: out && err,
            launch_refs,
        })
    }
}

fn process(dir: &Path, proof: &Trusted, plan: &Plan) -> Result<ProcessReceipt> {
    let op = &proof.operation;
    let action = &op["normalized_action"];
    let args = &action["arguments"];
    let context = &op["execution_context"];
    let result = &op["result"];
    let completed = matches!(op["status"].as_str(), Some("succeeded" | "failed"));
    let success = op["status"] == "succeeded"
        && result["exit_code"] == 0
        && result["termination"] == "completed";
    Ok(ProcessReceipt {
        scope: plan.scope.clone(),
        actor: proof.actor.clone(),
        sequence: proof.sequence,
        operation_id: field(op, "id")?.into(),
        process_id: field(result, "process_id")?.into(),
        command_digest: field(op, "action_digest")?.into(),
        arguments: args.clone(),
        input_paths: serde_json::from_value(args["input_paths"].clone())?,
        before_snapshot_id: field(result, "before_snapshot_id")?.into(),
        after_snapshot_id: field(result, "after_snapshot_id")?.into(),
        input_digest: field(result, "manifest_digest")?.into(),
        capture_digest: field(context, "capture_digest")?.into(),
        policy_digest: field(context, "policy_digest")?.into(),
        environment_digest: field(context, "environment_digest")?.into(),
        elapsed_ms: result["elapsed_ms"].as_u64(),
        exit_code: if success {
            Some(0)
        } else {
            result["exit_code"]
                .as_i64()
                .filter(|&v| v != 0)
                .and_then(|v| v.try_into().ok())
        },
        completed,
        reconciled: false,
        output: receipt_output(dir, proof, success)?,
    })
}

pub(super) fn receipt_facts(
    dir: &Path,
    plan: &Plan,
    evidence: &[Trusted],
    unresolved_failures: BTreeSet<String>,
) -> Result<Facts> {
    let mut facts = Facts {
        unresolved_failures,
        ..Default::default()
    };
    let mut selected = BTreeSet::new();
    for proof in evidence {
        let op = &proof.operation;
        let id = field(op, "id")?;
        let action = &op["normalized_action"];
        let context = &op["execution_context"];
        let result = &op["result"];
        if action["tool"] == "read_file" {
            let key = field(result, "path")?;
            if proof.actor != plan.observer
                || !plan.readable.contains(key)
                || context["capture_digest"] != plan.snapshot.capture_digest
            {
                continue;
            }
            if let Some(artifact) = result["artifact_id"].as_str() {
                load(
                    dir,
                    proof.artifacts.get(artifact).ok_or_else(conflict)?,
                    OBJECT_LIMIT,
                )?;
            }
            selected.insert(key.to_owned());
            facts.reads.push(ReadReceipt {
                scope: plan.scope.clone(),
                actor: proof.actor.clone(),
                operation_id: id.into(),
                path: key.into(),
                // Resolve the journal page against this immutable copy. Pages::collect
                // independently checks the original hash, contents and physical lines.
                snapshot_id: plan.snapshot.snapshot_id.clone(),
                capture_digest: field(context, "capture_digest")?.to_owned(),
                digest: field(result, "digest")?.to_owned(),
                start_line: result["start_line"]
                    .as_u64()
                    .and_then(|n| n.try_into().ok())
                    .ok_or_else(conflict)?,
                text: result["text"].as_str().ok_or_else(conflict)?.into(),
                paired_success: true,
            });
        } else {
            if action["arguments"]["input_paths"]
                .as_array()
                .is_none_or(|v| v.is_empty())
            {
                // Workspace shell runs cannot become validation evidence.
                continue;
            }
            let process = process(dir, proof, plan)?;
            if process.successful()
                && matches!(
                    process.output,
                    ExecutionOutput::Command {
                        complete: false,
                        ..
                    }
                )
            {
                // Retain the actual exit for diagnostics. It cannot earn
                // a reusable validation, module check or execution claim.
                facts.processes.push(process);
                continue;
            }
            let expected = digest(&json!([
                "closed-capture/1",
                plan.snapshot.capture_digest,
                process.input_paths
            ]));
            if let Some(closed) = plan.snapshot.manifest.project(&process.input_paths) {
                for script in closed.files.keys() {
                    if [".py", ".js", ".mjs", ".cjs"]
                        .iter()
                        .any(|s| script.ends_with(s))
                        && plan.readable.contains(script)
                    {
                        selected.insert(script.clone());
                    }
                }
            }
            if process.actor == plan.developer || process.actor.independent_of(&plan.developer) {
                facts.reusable.insert(process.process_id.clone());
            }
            facts.current_views.insert(id.into(), expected);
            facts
                .action_digests
                .insert(id.into(), process.action_digest());
            facts.processes.push(process);
        }
        facts.authorized.insert(id.into());
    }
    for path in selected {
        let Some(file) = plan.snapshot.manifest.files.get(&path) else {
            continue;
        };
        let payload = load_blob(dir, &file.digest, file.byte_length, OBJECT_LIMIT)?;
        if let Ok(source) = String::from_utf8(payload)
            && !source.contains('\0')
        {
            facts.sources.insert(path, source);
        }
    }

    Ok(facts)
}

pub struct Evaluated {
    pub(super) request: ReviewRequest,
    pub(super) admission: String,
    pub(super) revision: u64,
    pub(super) submission_digest: Option<String>,
    pub(super) plan: Plan,
    pub(super) assessment: Assessment,
}

impl Evaluated {
    pub fn assessment(&self) -> &Assessment {
        &self.assessment
    }
}

pub struct Materialized {
    follow_up: Option<super::feedback::FollowUp>,
    pub(super) project: super::configured::Checks,
    abbreviate: bool,
    pub(super) request: ReviewRequest,
    pub(super) key: String,
    revision: u64,
    plan: Plan,
    pub(super) facts: Facts,
}

impl Materialized {
    pub(super) fn module_command(
        &self,
        expected: &Value,
    ) -> (zeekagent_delegation::deliveries::CheckStatus, &'static str) {
        use zeekagent_delegation::deliveries::CheckStatus::*;
        let [process] = self.facts.processes.as_slice() else {
            return (Blocked, "A single issued command receipt is required.");
        };
        if expected.is_null()
            || process.actor != self.plan.observer
            || !self.facts.authorized.contains(&process.operation_id)
            || !matches!(&process.output, ExecutionOutput::Command { .. })
            || process.before_snapshot_id != process.after_snapshot_id
            || process.reconciled
            || ["program", "argv", "cwd", "input_paths"]
                .iter()
                .any(|&k| expected[k] != process.arguments[k])
            || expected["timeout_seconds"].is_number()
                && expected["timeout_seconds"] != process.arguments["timeout_seconds"]
            || process.policy_digest != self.plan.snapshot.policy_digest
            || process.environment_digest != self.plan.snapshot.environment_digest
            || self.facts.current_views.get(&process.operation_id) != Some(&process.capture_digest)
            || self
                .plan
                .snapshot
                .manifest
                .project(&process.input_paths)
                .is_none_or(|m| m.digest() != process.input_digest)
        {
            return (
                Blocked,
                "The process was not issued for the required frozen inputs.",
            );
        }
        if !process.completed {
            return (Blocked, "The command must be reconciled.");
        }
        if !process.successful() {
            return (Failed, "The command did not complete successfully.");
        }
        if !self.plan.criteria.is_empty() || !self.plan.coverage.is_empty() {
            return (
                Blocked,
                "A scoped reviewer must independently verify the additional criteria.",
            );
        }
        (
            Passed,
            "The required command completed successfully on the frozen inputs.",
        )
    }

    /// An explicit submission must match the original developer proposal,
    /// even if an independent worker published the current conclusion.
    pub fn checked_submission(
        &self,
        db: &rusqlite::Connection,
        report: Option<&Value>,
    ) -> Result<Option<super::Decision>> {
        let Some(doc) = super::current(db, &self.plan.scope.run_id)? else {
            return Ok(None);
        };
        let snapshot = &self.plan.snapshot;
        if report.is_some_and(|value| doc["submission_digest"] != digest(value))
            || doc["project_policy"] != json!(self.project.fingerprint)
            || doc["attempt"]["scope"] != json!(self.plan.scope)
            || doc["parent"] != json!(self.plan.developer)
            || doc["snapshot_digest"] != snapshot.manifest.digest()
            || doc["environment_digest"] != snapshot.environment_digest
            || doc["attempt"]["capture_digest"] != snapshot.capture_digest
            || doc["attempt"]["policy_digest"] != snapshot.policy_digest
            || doc["requirement_key"] != digest(&json!(self.request.requirements))
            || !super::record::publishable(db, &doc)?
        {
            return Ok(None);
        }
        let replacements = self.plan.regression_obligations();
        if (!replacements.is_empty() || doc["regression_obligations"].is_array())
            && doc["regression_obligations"] != json!(replacements)
            || self.plan.independent_required()
                && doc["status"] == "passed"
                && doc["observed_by"]["role"] == "developer"
        {
            return Ok(None);
        }
        let decision: super::Decision = serde_json::from_value(doc["decision"].clone())?;
        if decision.next == super::Next::Complete {
            super::record::confirm_pass(&doc)?;
        }
        Ok(Some(decision))
    }

    /// The initial read boundary for a follow-up projection within this review.
    pub fn frozen_request(&self) -> &ReviewRequest {
        &self.request
    }

    pub fn abbreviations_allowed(&self) -> bool {
        self.abbreviate
    }

    pub fn plan(&self) -> &Plan {
        &self.plan
    }

    /// Only machine-checked gaps for this admitted follow-up. No prior
    /// reviewer messages, conclusions, assertion keys or file data.
    pub fn evidence_gaps(&self) -> Option<Value> {
        match &self.follow_up {
            Some(super::feedback::FollowUp::Review(gaps)) => {
                Some(gaps.describe(&self.plan.coverage, &self.plan.passages))
            }
            _ => None,
        }
    }

    /// Only the admitted reference collector may see numeric samples from
    /// this developer. Separate verdicts and execution receipts remain required.
    pub fn review_inputs(&self, validation_enabled: bool) -> Value {
        if validation_enabled
            && matches!(
                self.follow_up,
                Some(super::feedback::FollowUp::CollectDeveloperReferences)
            )
        {
            return verify::AssertionCatalog::for_collection(
                &self.plan,
                &self.facts,
                self.abbreviate,
            );
        }
        self.available()
    }

    /// Current ids and observed checks only. Contents of unapproved files,
    /// command lines and output streams are deliberately omitted.
    pub fn available(&self) -> Value {
        verify::AssertionCatalog::observe(&self.plan, &self.facts, self.abbreviate).available()
    }

    /// A separate reference path keeps ordinary collection out of execution
    /// and independent-review semantics. Both admissions are rechecked in SQL.
    pub fn collected_script(
        &self,
        args: &Value,
        inputs: &[String],
    ) -> Option<(Measurement, String)> {
        let m = verify::collected_script(&self.plan, &self.facts, args, inputs)?;
        let source = self
            .facts
            .processes
            .iter()
            .find(|p| p.process_id == m.process_id)?;
        Some((m, source.actor.invocation_id.clone()))
    }

    pub fn measurement(
        &self,
        args: &Value,
        inputs: &[String],
        remeasure: Option<&str>,
    ) -> Option<Measurement> {
        verify::reuse_measurement(
            &self.plan,
            &self.facts,
            args,
            inputs,
            &self.plan.snapshot.environment_digest,
            remeasure,
        )
    }

    pub fn evaluate(self, report: Value) -> Result<Evaluated> {
        let submission_digest =
            (self.plan.observer == self.plan.developer).then(|| digest(&report));
        let check = if self.abbreviate {
            verify::assess
        } else {
            verify::assess_explicit
        };
        let report = self.project.proposal(report);
        let assessment = if report.is_null() && self.project_only() {
            Assessment::project_only(&self.plan, &self.facts, &self.project.commands)
        } else {
            check(&self.plan, &self.facts, report).and_then(|result| {
                result.with_project_checks(&self.plan, &self.facts, &self.project.commands)
            })
        }
        .map_err(|why| Error::new(422, "invalid_request", &why.to_string()))?;
        Ok(Evaluated {
            request: self.request,
            admission: self.key,
            revision: self.revision,
            submission_digest,
            plan: self.plan,
            assessment,
        })
    }
}

impl FrozenReview {
    pub fn evaluate(self, store: &Store, report: Value) -> Result<Evaluated> {
        self.materialize(store)?.evaluate(report)
    }

    pub fn materialize(self, store: &Store) -> Result<Materialized> {
        if self.epoch != store.epoch() {
            return Err(conflict());
        }
        self.resolve(store.directory())
    }

    pub async fn inspect(self, store: &Store) -> Result<Materialized> {
        if self.epoch != store.epoch() {
            return Err(conflict());
        }
        let path = store.directory().to_owned();
        tokio::task::spawn_blocking(move || self.resolve(&path))
            .await
            .map_err(|_| Error::unavailable())?
    }

    fn resolve(self, dir: &Path) -> Result<Materialized> {
        let request = self.request;
        let current = match self.closed_manifest {
            Some(projected) => projected,
            None => manifest(dir, &self.metadata["manifest"])?,
        };
        let mut requirements = request.requirements.clone();
        self.project.augment(&mut requirements)?;
        let rendered = current.files.keys().any(|key| {
            request.readable.contains(key)
                && [".html", ".htm", ".jsx", ".tsx", ".vue"]
                    .iter()
                    .any(|suffix| key.to_ascii_lowercase().ends_with(suffix))
        });
        requirements
            .protect(self.strategy, rendered)
            .map_err(|_| conflict())?;
        let mut changed_paths = BTreeSet::new();
        let mut previous_versions = BTreeMap::new();
        // Verify bytes outside the writer. A matching hash alone never
        // authorizes a read, and the original bytes are not sent to a model.
        for (hash, size) in &self.removal_sources {
            load_blob(dir, hash, *size, OBJECT_LIMIT)?;
        }
        let present = if self.removal_sources.is_empty() {
            BTreeSet::new()
        } else {
            current
                .files
                .keys()
                .chain(&current.directories)
                .map(|k| k.to_lowercase())
                .collect()
        };
        for entry in self.changes["files"].as_array().ok_or_else(conflict)? {
            let key = field(entry, "path")?;
            if entry["continuous"] != true
                || entry["after_hash"] != json!(current.files.get(key).map(|v| &v.digest))
                || entry["after_hash"].is_null()
                    && (entry["kind"] != "delete"
                        || present.contains(&key.to_lowercase())
                        || !self
                            .removal_sources
                            .contains_key(field(entry, "before_hash")?))
            {
                return Err(conflict());
            }
            if let Some(prior) = entry["before_hash"].as_str() {
                previous_versions.insert(key.into(), prior.into());
            }
            changed_paths.insert(key.into());
        }
        if self.infer_entry {
            // The repair may have introduced the first product file or the
            // package main. A declared or conventional entry takes priority.
            requirements.select_entry(&changed_paths);
        }
        let mut plan = Plan {
            scope: self.scope,
            developer: self.developer,
            observer: self.observer,
            owner: requirements.owner.clone(),
            strategy: self.strategy,
            requires_independent: requirements.requires_independent,
            requires_process: requirements.requires_process,
            isolated: true,
            automatic: requirements.automatic,
            max_repairs: requirements.max_repairs,
            snapshot: Snapshot {
                snapshot_id: request.snapshot_id.clone(),
                manifest: current,
                environment_digest: request.environment_digest.clone(),
                policy_digest: request.policy_digest.clone(),
                capture_digest: request.capture_digest.clone(),
            },
            readable: request.readable.clone(),
            changed_paths,
            previous_versions,
            original: requirements.original,
            passages: requirements.passages,
            criteria: requirements.criteria,
            coverage: requirements.coverage,
            cli_entry: requirements.cli_entry,
            post_recovery_write: requirements.post_recovery_write,
        };
        plan.validate().map_err(|_| conflict())?;
        let facts = receipt_facts(dir, &plan, &self.evidence, self.failures)?;
        if self.infer_entry
            && let Some(entry) = plan.observed_cli_entry(&facts)
        {
            plan.cli_entry = Some(entry);
            plan.validate().map_err(|_| conflict())?;
        }
        Ok(Materialized {
            follow_up: self.follow_up,
            project: self.project,
            abbreviate: self.abbreviate,
            request,
            key: self.key,
            revision: self.input_revision,
            plan,
            facts,
        })
    }
}
