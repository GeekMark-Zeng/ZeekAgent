//! Process records belong to the immutable operation and actor that produced
//! them. A process name or a zero exit code on its own is not an assertion.
use std::collections::BTreeMap;

use crate::{
    BrowserProof, ExecutionOutput, Facts, Issue, Manifest, Plan, ProcessReceipt, TestIndex,
    bytes_digest, hex_id, token,
};

pub(crate) fn binding(
    plan: &Plan,
    facts: &Facts,
    record: &ProcessReceipt,
) -> Result<Manifest, Issue> {
    let same = record.actor == plan.observer;
    if record.scope != plan.scope
        || !record.actor.valid()
        || !token(&record.operation_id)
        || !token(&record.process_id)
        || record.sequence == 0
        || (!same
            && !(facts.reusable.contains(&record.process_id)
                && (record.actor == plan.developer
                    || record.actor.independent_of(&plan.developer))))
    {
        return Err(Issue::Owner);
    }
    if !facts.authorized.contains(&record.operation_id) {
        return Err(Issue::Permission);
    }
    if !hex_id(&record.command_digest, "sha256:")
        || !token(&record.before_snapshot_id)
        || record.before_snapshot_id != record.after_snapshot_id
        || record.reconciled
        || !record.arguments.is_object()
        || facts.action_digests.get(&record.operation_id) != Some(&record.action_digest())
    {
        return Err(Issue::Receipt);
    }
    let current = &plan.snapshot;
    let capture = facts
        .current_views
        .get(&record.operation_id)
        .unwrap_or(&current.capture_digest);
    if !hex_id(capture, "sha256:")
        || record.capture_digest != *capture
        || record.policy_digest != current.policy_digest
        || record.environment_digest != current.environment_digest
    {
        return Err(Issue::Environment);
    }
    let Some(closed) = current.manifest.project(&record.input_paths) else {
        return Err(Issue::Inputs);
    };
    if closed.files.keys().any(|key| !plan.readable.contains(key)) {
        return Err(Issue::Permission);
    }
    if closed.digest() != record.input_digest {
        return Err(Issue::Inputs);
    }
    if serde_json::to_value(&record.input_paths).ok().as_ref()
        != record.arguments.get("input_paths")
    {
        return Err(Issue::Inputs);
    }
    Ok(closed)
}

pub(crate) enum Proof<'a> {
    Command(TestIndex),
    Browser(BrowserProof<'a>),
}

pub(crate) struct Valid<'a> {
    pub proof: Proof<'a>,
    pub inputs: Manifest,
}

impl<'a> Valid<'a> {
    fn load(plan: &Plan, facts: &Facts, process: &'a ProcessReceipt) -> Result<Self, Issue> {
        let inputs = binding(plan, facts, process)?;
        if !process.successful() {
            return Err(Issue::Execution);
        }
        let proof = match &process.output {
            ExecutionOutput::Command {
                stderr,
                stdout,
                stderr_digest,
                stdout_digest,
                complete,
                ..
            } => {
                if !*complete
                    || bytes_digest(stderr.as_bytes()) != *stderr_digest
                    || bytes_digest(stdout.as_bytes()) != *stdout_digest
                {
                    return Err(Issue::Receipt);
                }
                Proof::Command(TestIndex::observe(
                    process,
                    &inputs,
                    facts,
                    plan.cli_entry.as_deref(),
                ))
            }
            ExecutionOutput::Browser { .. } => {
                if !process.arguments["entry_path"]
                    .as_str()
                    .is_some_and(|p| inputs.files.contains_key(p))
                {
                    return Err(Issue::Inputs);
                }
                Proof::Browser(BrowserProof::observe(process).ok_or(Issue::Browser)?)
            }
        };
        Ok(Self { proof, inputs })
    }
}

pub(crate) struct Index<'a> {
    records: BTreeMap<&'a str, Result<Valid<'a>, Issue>>,
}

impl<'a> Index<'a> {
    pub fn build(plan: &Plan, facts: &'a Facts, identifiers: &[&str]) -> Self {
        let identifiers: std::collections::BTreeSet<_> = identifiers.iter().copied().collect();
        let mut records = BTreeMap::new();
        let mut by_id = BTreeMap::new();
        let mut by_operation = BTreeMap::new();
        let mut latest = BTreeMap::new();
        for entry in &facts.processes {
            let key = entry.process_id.as_str();
            let op = entry.operation_id.as_str();
            if by_id.insert(key, entry).is_some() {
                records.insert(key, Err(Issue::Receipt));
            }
            if let Some(previous) = by_operation.insert(op, key) {
                records.insert(previous, Err(Issue::Receipt));
                records.insert(key, Err(Issue::Receipt));
            }
            if entry.scope == plan.scope && !entry.successful() {
                let request = identity(entry);
                let seq = latest.entry(request).or_insert(0);
                *seq = (*seq).max(entry.sequence);
            }
        }
        for (key, entry) in by_id {
            if !identifiers.contains(&key) || records.contains_key(key) {
                continue;
            }
            let proof = if latest
                .get(&identity(entry))
                .is_some_and(|seq| *seq >= entry.sequence)
            {
                Err(Issue::Execution)
            } else {
                Valid::load(plan, facts, entry)
            };
            records.insert(key, proof);
        }
        Self { records }
    }

    pub fn get(&self, id: &str) -> Result<&Valid<'a>, Issue> {
        self.records
            .get(id)
            .ok_or(Issue::Receipt)?
            .as_ref()
            .map_err(|err| *err)
    }
}

fn identity(record: &ProcessReceipt) -> String {
    let mut args = record.arguments.clone();
    if let Some(values) = args.as_object_mut() {
        values.remove("timeout_seconds");
    }
    crate::digest(&serde_json::json!([
        args,
        record.input_digest,
        record.environment_digest
    ]))
}
