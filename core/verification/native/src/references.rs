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
            let mut steps = vec![];
            let mut aliases = BTreeSet::new();
            match &proof.proof {
                Proof::Command(tests) => {
                    for (path, name) in tests.sources() {
                        if !proof.inputs.files.contains_key(path) {
                            continue;
                        }
                        methods.insert(name);
                        if !abbreviate {
                            continue;
                        }
                        let key = (id.clone(), name.to_owned());
                        catalog
                            .methods
                            .entry(key)
                            .and_modify(|existing| {
                                if existing.as_deref() != Some(path) {
                                    *existing = None;
                                }
                            })
                            .or_insert_with(|| Some(path.into()));
                        if catalog.aliases.len() < MAX_OFFERS {
                            aliases.insert(catalog.remember(
                                &signature,
                                json!({
                                    "process_id":id,"test_name":name,"test_path":path
                                }),
                            ));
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
            let mut row = json!({"process_id":id,"inputs":record.input_paths,"tests":methods,"browser_steps":steps});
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
