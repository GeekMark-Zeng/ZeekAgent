//! Short references address successful, authenticated assertions. They are
//! expanded before the unchanged report schema and live receipt checks run.
use crate::{
    ExecutionOutput, Facts, Plan, digest,
    receipts::{Index, Proof},
};
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

const MAX_OFFERS: usize = 1024;

#[derive(Default)]
pub struct AssertionCatalog {
    aliases: BTreeMap<String, Option<Value>>,
    methods: BTreeMap<(String, String), Option<String>>,
    commands: BTreeSet<String>,
    rows: Vec<Value>,
    steps: BTreeSet<(String, u64)>,
}

impl AssertionCatalog {
    pub fn observe(plan: &Plan, facts: &Facts, abbreviate: bool) -> Self {
        let mut catalog = Self::default();
        if plan.validate().is_err() {
            return catalog;
        }
        let ids = facts
            .processes
            .iter()
            .map(|p| p.process_id.as_str())
            .collect::<Vec<_>>();
        let index = Index::build(plan, facts, &ids);
        for record in &facts.processes {
            let id = &record.process_id;
            let Ok(proof) = index.get(id) else { continue };
            // Index::build has verified the action (including owner, generation,
            // policy and inputs) and output. Hash once per process, not per test.
            let signature = if abbreviate {
                let result = match &record.output {
                    ExecutionOutput::Command {
                        stdout_digest,
                        stderr_digest,
                        launch_refs,
                        ..
                    } => json!([stdout_digest, stderr_digest, launch_refs]),
                    ExecutionOutput::Browser { report_digest, .. } => json!(report_digest),
                };
                digest(&json!([
                    "assertion-source/1",
                    facts.action_digests[&record.operation_id],
                    record.before_snapshot_id,
                    result
                ]))
            } else {
                String::new()
            };
            let mut methods = BTreeSet::new();
            let mut launches = BTreeMap::new();
            let mut sources = BTreeMap::<&str, Vec<&str>>::new();
            let mut steps = vec![];
            let mut aliases = BTreeSet::new();
            match &proof.proof {
                Proof::Command(tests) => {
                    if abbreviate {
                        catalog.commands.insert(id.clone());
                        for (path, name, unique) in tests.spellings() {
                            let selected = (unique && proof.inputs.files.contains_key(path))
                                .then(|| path.to_owned());
                            catalog
                                .methods
                                .entry((id.clone(), name.to_owned()))
                                .and_modify(|existing| {
                                    if *existing != selected {
                                        *existing = None;
                                    }
                                })
                                .or_insert(selected);
                        }
                    }
                    for (path, name) in tests.sources() {
                        if !proof.inputs.files.contains_key(path) {
                            continue;
                        }
                        methods.insert(name);
                        if !abbreviate {
                            sources.entry(path).or_default().push(name);
                            continue;
                        }
                        if catalog.aliases.len() < MAX_OFFERS {
                            let key = catalog.remember(
                                &signature,
                                json!({
                                    "process_id":id,"test_name":name,"test_path":path
                                }),
                            );
                            if plan.cli_entry.is_some()
                                && let Some(test) = tests.get(path, name)
                            {
                                launches.insert(key.clone(), test.launches);
                            }
                            aliases.insert(key);
                        }
                    }
                }
                Proof::Browser(browser) => {
                    for index in browser.steps() {
                        steps.push(index);
                        if abbreviate {
                            catalog.steps.insert((id.clone(), index as u64));
                        }
                        if abbreviate && catalog.aliases.len() < MAX_OFFERS {
                            aliases.insert(catalog.remember(
                                &signature,
                                json!({"process_id":id,"browser_step":index}),
                            ));
                        }
                    }
                }
            }
            let receipt_only = methods.is_empty() && steps.is_empty();
            let mut row = json!({"process_id":id,"inputs":record.input_paths,"tests":methods,"browser_steps":steps});
            if !sources.is_empty() {
                row["test_sources"] = json!(sources);
            }
            if receipt_only {
                row["receipt_only"] = json!(true);
                row["reason"] = if crate::command::NodeRunner::explicit_suite(record)
                    .is_some_and(|path| proof.inputs.files.contains_key(&path))
                {
                    json!(concat!(
                        "No named assertion was bound to this Node suite. ",
                        "A successful process or printed label is supporting output only. ",
                        "Check for registered node:test cases before using node --test. ",
                        "Do not invent method names or re-run an unchanged custom script."
                    ))
                } else {
                    json!(
                        "Supporting output only. Cite a named assertion from an executed test file or browser step."
                    )
                };
            }
            if !launches.is_empty() {
                row["verified_cli_launches"] = json!(launches);
            }
            if !aliases.is_empty() {
                row["assertion_refs"] = json!(aliases);
            }
            catalog.rows.push(row);
        }
        catalog
    }

    fn remember(&mut self, source: &str, assertion: Value) -> String {
        let signature = digest(&json!([source, assertion]));
        let key = format!("E{}", &signature[7..19]);
        self.aliases
            .entry(key.clone())
            .and_modify(|entry| {
                if entry.as_ref() != Some(&assertion) {
                    *entry = None;
                }
            })
            .or_insert(Some(assertion));
        key
    }

    /// Only the ordinary, read-only reference collector can receive a
    /// developer's verified timing summary. It carries no assertion key.
    pub fn for_collection(plan: &Plan, facts: &Facts, abbreviate: bool) -> Value {
        let mut catalog = Self::observe(plan, facts, abbreviate);
        let mut remaining = 3;
        let mut attempts = 0;
        for record in facts.processes.iter().rev() {
            if record.actor != plan.developer
                || crate::measurement::script_path(&record.arguments).is_none()
            {
                continue;
            }
            attempts += 1;
            if attempts > 8 || remaining == 0 {
                break;
            }
            let Some(row) = catalog
                .rows
                .iter_mut()
                .find(|row| row["receipt_only"] == true && row["process_id"] == record.process_id)
            else {
                continue;
            };
            if let Some(sample) = crate::measurement::review_summary(plan, facts, record) {
                row["recorded_measurement"] = sample;
                row["reason"] = json!(
                    "Existing timing only. Reuse for performance figures. A named assertion is separate."
                );
                remaining -= 1;
            }
        }
        catalog.available()
    }

    pub fn available(self) -> Value {
        let mut rows = self.rows;
        for row in &mut rows {
            if let Some(proposed) = row.get_mut("assertion_refs") {
                let mut brief = serde_json::Map::new();
                for key in proposed
                    .as_array()
                    .into_iter()
                    .flatten()
                    .filter_map(Value::as_str)
                {
                    if let Some(Some(reference)) = self.aliases.get(key) {
                        let mut selection = reference.clone();
                        selection.as_object_mut().unwrap().remove("process_id");
                        brief.insert(key.into(), selection);
                    }
                }
                *proposed = Value::Object(brief);
            }
        }
        Value::Array(rows)
    }

    fn expand_one(&self, reference: &Value, claimed: Option<&Value>) -> Option<Value> {
        if let Some(code) = reference.as_str() {
            return self.aliases.get(code)?.clone();
        }
        let object = reference.as_object()?;
        if object.keys().any(|k| {
            !matches!(
                k.as_str(),
                "process_id" | "test_name" | "test_path" | "browser_step"
            )
        }) {
            return None;
        }
        let method = reference.get("test_name").and_then(Value::as_str);
        let step = reference.get("browser_step").and_then(Value::as_u64);
        if method.is_some() == step.is_some() {
            return None;
        }
        let candidates = if let Some(given) = object.get("process_id") {
            vec![given.as_str()?]
        } else {
            claimed?
                .as_array()?
                .iter()
                .map(Value::as_str)
                .collect::<Option<Vec<_>>>()?
        };
        if candidates.len() > 64 {
            return None;
        }
        let mut found = None;
        for id in candidates {
            let mut exact = if let Some(name) = method {
                let Some(Some(path)) = self.methods.get(&(id.into(), name.into())) else {
                    continue;
                };
                json!({"process_id":id,"test_path":path,"test_name":name})
            } else {
                let number = step?;
                if !self.steps.contains(&(id.into(), number)) {
                    continue;
                }
                json!({"process_id":id,"browser_step":number})
            };
            for (field, value) in object {
                if value.is_null() && exact.get(field).is_none() {
                    exact[field] = Value::Null;
                }
            }
            if object.iter().all(|(k, v)| exact.get(k) == Some(v)) {
                if found.is_some() {
                    return None;
                }
                found = Some(exact);
            }
        }
        found
    }

    // Recover an omitted item index before removing unsupported diagnostic
    // references. Resolve its siblings against the original aggregate, never
    // against a smaller set that could make an ambiguous citation look unique.
    fn diagnostic_index(&self, refs: &[Value], gaps: &[usize], aggregate: &Value) -> Option<Value> {
        let allowed = aggregate.as_array().filter(|ids| ids.len() <= 256)?;
        let mut ids = Vec::new();
        for (slot, assertion) in refs.iter().enumerate() {
            let id = if gaps.contains(&slot) {
                let id = assertion["process_id"].as_str()?;
                // A typo in a file-backed test cannot designate a supporting
                // process. Only an authenticated diagnostic has no test source.
                if assertion["test_name"].as_str()?.trim().is_empty()
                    || !self
                        .rows
                        .iter()
                        .any(|row| row["process_id"] == id && row["receipt_only"] == true)
                {
                    return None;
                }
                id.to_owned()
            } else {
                self.expand_one(assertion, Some(aggregate))?["process_id"]
                    .as_str()?
                    .to_owned()
            };
            if !allowed.iter().any(|v| v == &id) {
                return None;
            }
            if !ids.contains(&id) {
                ids.push(id);
            }
        }
        Some(json!(ids))
    }

    /// The proposed format allows a process and test name without a path.
    /// Only the actual receipt can supply that path. A successful diagnostic
    /// command with no file-backed test is usable as context, never as a test.
    pub(crate) fn review_proposal(&self, mut report: Value) -> Value {
        use std::sync::LazyLock;
        static PROPOSAL: LazyLock<jsonschema::Validator> = LazyLock::new(|| {
            jsonschema::validator_for(&crate::submission_schema(false, true))
                .expect("pinned verification proposal")
        });
        let Some(rows) = report["acceptance_items"]
            .as_array()
            .filter(|r| r.len() <= 64)
        else {
            return report;
        };
        let mut gaps = BTreeMap::<usize, Vec<usize>>::new();
        let mut indexes = BTreeMap::new();
        let mut missing = 0;
        for (index, row) in rows.iter().enumerate() {
            if report["status"] == "passed" && row["status"] != "passed" {
                return report;
            }
            let Some(refs) = row["scenario"]["assertions"]
                .as_array()
                .filter(|r| r.len() <= 32)
            else {
                continue;
            };
            for (slot, assertion) in refs.iter().enumerate() {
                let Some(id) = assertion["process_id"].as_str() else {
                    continue;
                };
                if assertion.get("test_path").is_some()
                    || !assertion["test_name"].is_string()
                    || self.expand_one(assertion, None).is_some()
                {
                    continue;
                }
                // Never normalize scope errors, a hidden process, or an
                // explicitly empty receipt list into a recoverable gap.
                if !self.commands.contains(id)
                    || !row
                        .get("process_ids")
                        .unwrap_or(&report["process_ids"])
                        .as_array()
                        .is_some_and(|ids| ids.iter().any(|v| v == id))
                    || ["given", "when", "then", "observed", "oracle"]
                        .iter()
                        .any(|&key| {
                            row["scenario"][key]
                                .as_str()
                                .is_none_or(|s| s.trim().is_empty())
                        })
                {
                    return report;
                }
                gaps.entry(index).or_default().push(slot);
                missing += 1;
            }
            if row.get("process_ids").is_none()
                && let Some(slots) = gaps.get(&index)
            {
                let Some(ids) = self.diagnostic_index(refs, slots, &report["process_ids"]) else {
                    return report;
                };
                indexes.insert(index, ids);
            }
        }
        if missing == 0 || missing > 128 || !PROPOSAL.is_valid(&report) {
            return report;
        }
        for (&index, slots) in &gaps {
            let row = &mut report["acceptance_items"][index];
            if let Some(ids) = indexes.remove(&index) {
                row["process_ids"] = ids;
            }
            if row["status"] != "failed" {
                row["status"] = json!("blocked");
            }
            let entries = row["scenario"]["assertions"].as_array_mut().unwrap();
            for &slot in slots.iter().rev() {
                entries.remove(slot);
            }
            if entries.is_empty() {
                row.as_object_mut().unwrap().remove("scenario");
            }
        }
        report.as_object_mut().unwrap().remove("user_answer");
        if report["status"] != "failed" {
            report["status"] = json!("blocked");
            report["summary"] = json!(format!(
                "Could not bind {missing} assertion reference(s) in {} observation(s) to executed test files. \
                 Inline commands do not establish named tests.",
                gaps.len()
            ));
        }
        report
    }

    /// Fill only absent fields. Conflicting, ambiguous and malformed references
    /// retain their original values and must pass the normal strict validation.
    pub fn expand(&self, mut candidate: Value) -> Value {
        let outer = candidate.get("process_ids").cloned();
        let mut all = Vec::new();
        let mut seen = BTreeSet::new();
        let Some(rows) = candidate
            .get_mut("acceptance_items")
            .and_then(Value::as_array_mut)
            .filter(|v| v.len() <= 64)
        else {
            return candidate;
        };
        for row in rows.iter_mut() {
            let stated = row.get("process_ids").or(outer.as_ref());
            let Some(assertions) = row["scenario"]["assertions"]
                .as_array()
                .filter(|a| !a.is_empty() && a.len() <= 32)
            else {
                continue;
            };
            let mut ids = vec![];
            let mut resolved = Vec::new();
            for assertion in assertions {
                let Some(value) = self.expand_one(assertion, stated) else {
                    break;
                };
                let Some(id) = value["process_id"].as_str() else {
                    break;
                };
                if !ids.iter().any(|key| key == id) {
                    ids.push(id.to_owned());
                }
                resolved.push(value);
            }
            if resolved.len() != assertions.len() {
                continue;
            }
            row["scenario"]["assertions"] = Value::Array(resolved);
            if row.get("process_ids").is_none() {
                row["process_ids"] = json!(ids);
            }
        }
        if outer.is_none() {
            // An explicitly cited supporting process can cover dependencies
            // outside a browser receipt even when it owns no named assertion.
            for id in rows
                .iter()
                .filter_map(|r| r["process_ids"].as_array())
                .flatten()
                .filter_map(Value::as_str)
            {
                if seen.insert(id) {
                    all.push(id);
                }
            }
            if !all.is_empty() {
                candidate["process_ids"] = json!(all);
            }
        }
        candidate
    }
}
