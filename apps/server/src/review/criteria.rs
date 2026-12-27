//! The model sees assignment-local spellings. No shorthand is stored as a
//! verification reference or applied to evidence, quotations or source labels.
use super::*;
use std::collections::BTreeMap;

#[derive(Default)]
pub(super) struct Criteria {
    full: BTreeMap<String, String>,
}

impl Criteria {
    pub fn offer(enabled: bool, context: &str, description: &mut Value) -> Self {
        if !enabled {
            return Self::default();
        }
        let mut full = BTreeMap::new();
        let mut short = BTreeMap::new();
        let mut suffixes = BTreeSet::new();
        let mut meanings = BTreeMap::new();
        for (section, key) in [("assigned", "criterion_id"), ("checks", "id")] {
            for row in description[section].as_array().into_iter().flatten() {
                let Some(id) = row[key].as_str() else {
                    return Self::default();
                };
                if let Some(previous) = meanings.insert(id, &row["requirement"]) {
                    if previous != &row["requirement"] {
                        return Self::default();
                    }
                    continue;
                }
                // Distinct ordinals and distinct checksums ensure that changing
                // a single character cannot silently select another criterion.
                let hash = digest(&json!(["review-criterion/1", context, id]));
                let suffix = &hash[7..19];
                if !suffixes.insert(suffix.to_owned()) {
                    return Self::default();
                }
                let code = format!("C{}-{suffix}", full.len() + 1);
                short.insert(id.to_owned(), code.clone());
                full.insert(code, id.to_owned());
            }
        }
        let replace = |value: &mut Value| {
            if let Some(code) = value.as_str().and_then(|s| short.get(s)) {
                *value = Value::String(code.clone());
            }
        };
        for (section, key) in [("assigned", "criterion_id"), ("checks", "id")] {
            for row in description[section].as_array_mut().into_iter().flatten() {
                replace(&mut row[key]);
            }
        }
        for path in ["/post_recovery_write", "/keyed_retries/criteria"] {
            if let Some(values) = description.pointer_mut(path).and_then(Value::as_array_mut) {
                values.iter_mut().for_each(replace);
            }
        }
        if let Some(minima) = description
            .get_mut("minimum_distinct_assertions_by_criterion")
            .and_then(Value::as_object_mut)
        {
            for (id, count) in std::mem::take(minima) {
                minima.insert(short.get(&id).cloned().unwrap_or(id), count);
            }
        }
        Self { full }
    }

    pub fn schema(&self, submit: &mut ToolDefinition, inspection: bool) {
        if self.full.is_empty() {
            return;
        }
        let allowed = json!({
            "type":"string", "enum":self.full.keys().collect::<Vec<_>>(),
            "description":"Copy the exact criterion_id from this assignment. Keep passage labels separate."
        });
        if inspection {
            submit.parameters["properties"]["observations"]["items"]["properties"]["criterion_id"] =
                allowed;
        } else {
            let property =
                &mut submit.parameters["$defs"]["AcceptanceEvidence"]["properties"]["criterion_id"];
            *property = json!({"anyOf":[allowed, {"type":"null"}], "default":null});
        }
    }

    /// Reject the whole proposal before journaling any unknown identity.
    /// Keep the untouched evidence and labels for the regular verifier.
    pub fn resolve(&self, proposal: &mut serde_json::Map<String, Value>) {
        if self.full.is_empty() {
            return;
        }
        let expand = |row: &mut serde_json::Map<String, Value>| match row.get_mut("criterion_id") {
            None | Some(Value::Null) => true,
            Some(Value::String(id)) => {
                if let Some(canonical) = self.full.get(id) {
                    id.clone_from(canonical);
                    true
                } else {
                    self.full.values().any(|known| known == id)
                }
            }
            _ => false,
        };
        // Inspection also permits a single top-level observation.
        let valid = expand(proposal)
            && ["observations", "acceptance_items"].iter().all(|&key| {
                proposal
                    .get_mut(key)
                    .and_then(Value::as_array_mut)
                    .is_none_or(|rows| {
                        rows.len() <= 64
                            && rows.iter_mut().filter_map(Value::as_object_mut).all(expand)
                    })
            });
        if !valid {
            let blocked =
                prompt::block("The report references a criterion outside this assignment.");
            *proposal = blocked.as_object().expect("blocked report").clone();
        }
    }
}
