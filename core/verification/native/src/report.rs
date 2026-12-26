use std::collections::{BTreeMap, BTreeSet};
use std::sync::LazyLock;

use serde::{Deserialize, Serialize};
use serde_json::{Value, json};

use crate::{Error, Plan, Result, path, token};

pub(crate) fn validate_report(value: &Value) -> Result<()> {
    static CONTRACT: LazyLock<jsonschema::Validator> = LazyLock::new(|| {
        let schema: Value = serde_json::from_str(include_str!(
            "../../../../contracts/schemas/verification-report.schema.json"
        ))
        .expect("pinned verification schema");
        jsonschema::validator_for(&schema).expect("valid verification schema")
    });
    if !CONTRACT.is_valid(value)
        || value["summary"]
            .as_str()
            .is_none_or(|s| s.trim().is_empty())
    {
        return Err(Error::Report);
    }
    let deps = strings(&value["dependency_paths"], true)?;
    let affected = strings(&value["affected_paths"], true)?;
    let processes = strings(&value["process_ids"], false)?;
    if value["status"] == "failed" && value["findings"].as_array().is_none_or(Vec::is_empty) {
        return Err(Error::Report);
    }
    for item in value["acceptance_items"].as_array().into_iter().flatten() {
        let ids = strings(&item["process_ids"], false)?;
        if !ids.is_subset(&processes)
            || strings(&item["dependency_paths"], true)?
                .iter()
                .any(|p| !deps.contains(p) && !affected.contains(p))
            || (item["status"] != "failed" && !item["failure_origin"].is_null())
            || (value["status"] == "passed" && item["status"] != "passed")
            || ["requirement", "evidence"]
                .iter()
                .any(|field| item[field].as_str().is_none_or(|s| s.trim().is_empty()))
        {
            return Err(Error::Report);
        }
        let scenario = &item["scenario"];
        if scenario.is_object()
            && ["given", "when", "then", "observed", "oracle"]
                .iter()
                .any(|field| scenario[field].as_str().is_none_or(|v| v.trim().is_empty()))
        {
            return Err(Error::Report);
        }
        for reference in scenario["assertions"].as_array().into_iter().flatten() {
            let process = reference["process_id"].as_str().ok_or(Error::Report)?;
            if !ids.contains(process)
                || reference["test_path"].as_str().is_some_and(|p| !path(p))
                || reference["test_name"]
                    .as_str()
                    .is_some_and(|s| s.trim().is_empty())
                || (!reference["browser_step"].is_null() && !reference["browser_step"].is_u64())
            {
                return Err(Error::Report);
            }
        }
    }
    Ok(())
}

fn strings(value: &Value, is_path: bool) -> Result<BTreeSet<&str>> {
    let mut names = BTreeSet::new();
    for field in value.as_array().into_iter().flatten() {
        let name = field.as_str().ok_or(Error::Report)?;
        if !(if is_path { path(name) } else { token(name) }) || !names.insert(name) {
            return Err(Error::Report);
        }
    }
    Ok(names)
}

#[derive(Debug, Clone, Serialize, Deserialize, PartialEq, Eq)]
#[serde(deny_unknown_fields)]
pub struct SourceBinding {
    pub criterion_id: String,
    pub input_id: String,
    pub start: usize,
    pub end: usize,
    pub observations: Vec<usize>,
}

pub(crate) fn normalize(plan: &Plan, mut candidate: Value) -> Result<(Value, Vec<SourceBinding>)> {
    let object = candidate.as_object_mut().ok_or(Error::Report)?;
    let matrix = object.remove("source_bindings");
    let mut labels = vec![vec![]; plan.passages.len()];
    let mut explicit = false;
    let observations = object
        .get_mut("acceptance_items")
        .and_then(Value::as_array_mut);
    if let Some(items) = observations {
        for (i, item) in items.iter_mut().enumerate() {
            let Some(passages) = item
                .as_object_mut()
                .ok_or(Error::Report)?
                .remove("source_passage_ids")
            else {
                continue;
            };
            explicit = true;
            for key in passages.as_array().ok_or(Error::Report)? {
                let name = key.as_str().ok_or(Error::Report)?;
                let position = name
                    .strip_prefix('p')
                    .and_then(|v| v.parse::<usize>().ok())
                    .filter(|v| *v > 0 && *v <= labels.len() && name == format!("p{v}"))
                    .ok_or(Error::Report)?;
                let row = &mut labels[position - 1];
                if row.contains(&i) {
                    return Err(Error::Report);
                }
                row.push(i);
            }
        }
    }
    validate_report(&candidate)?;
    let empty = Vec::new();
    let items = candidate["acceptance_items"].as_array().unwrap_or(&empty);
    if let Some(matrix) = matrix {
        let rows: Vec<Vec<usize>> = serde_json::from_value(matrix).map_err(|_| Error::Report)?;
        if rows.len() != labels.len()
            || rows.iter().any(|row| {
                row.len() > 64
                    || row.iter().any(|i| *i >= items.len())
                    || row.iter().collect::<BTreeSet<_>>().len() != row.len()
            })
        {
            return Err(Error::Report);
        }
        if explicit && labels != rows {
            // A provided gap always survives an alternative spelling.
            for (row, inline) in rows.iter().zip(&mut labels) {
                if row.is_empty() || inline.is_empty() {
                    inline.clear();
                } else if row != inline {
                    return Err(Error::Report);
                }
            }
        } else {
            labels = rows;
        }
    } else if !explicit {
        for (i, original) in plan.passages.iter().enumerate() {
            let id = original.criterion_id();
            let unique = plan
                .passages
                .iter()
                .filter(|other| other.text == original.text)
                .count()
                == 1;
            for (n, item) in items.iter().enumerate() {
                if item["requirement"] == original.text
                    && (item["criterion_id"] == id || unique && item["criterion_id"].is_null())
                {
                    labels[i].push(n);
                }
            }
        }
    }
    let bindings = plan
        .passages
        .iter()
        .zip(labels)
        .map(|(p, indices)| SourceBinding {
            criterion_id: p.criterion_id(),
            input_id: p.input_id.clone(),
            start: p.start,
            end: p.end,
            observations: indices,
        })
        .collect();
    Ok((candidate, bindings))
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Patch {
    replacements: Vec<Replacement>,
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
struct Replacement {
    unavailable_id: String,
    process_ids: Vec<String>,
}

/// Correct only process references on an existing report, never a verdict or
/// observation. The corrected report still goes through full evidence admission.
pub fn citation_patch(
    report: &Value,
    unavailable: &BTreeSet<String>,
    available: &BTreeSet<String>,
    patch: Value,
) -> Result<Value> {
    validate_report(report)?;
    let patch: Patch = serde_json::from_value(patch).map_err(|_| Error::Patch)?;
    if patch.replacements.len() > 256 {
        return Err(Error::Limit);
    }
    let previous = strings(&report["process_ids"], false)?;
    let mut repairs = BTreeMap::new();
    for item in patch.replacements {
        if !unavailable.contains(&item.unavailable_id)
            || available.contains(&item.unavailable_id)
            || !previous.contains(item.unavailable_id.as_str())
            || item
                .process_ids
                .iter()
                .any(|id| !available.contains(id) || unavailable.contains(id))
            || item.process_ids.len() > 64
            || repairs
                .insert(item.unavailable_id, item.process_ids)
                .is_some()
        {
            return Err(Error::Patch);
        }
    }
    let replace = |value: &mut Value| -> Result<()> {
        let Some(list) = value.as_array_mut() else {
            return Ok(());
        };
        let mut changed = Vec::new();
        let mut seen = BTreeSet::new();
        for v in list.iter() {
            let key = v.as_str().ok_or(Error::Patch)?;
            if let Some(replacements) = repairs.get(key) {
                for new in replacements {
                    if seen.insert(new.as_str()) {
                        changed.push(json!(new));
                    }
                }
            } else if seen.insert(key) {
                changed.push(json!(key));
            }
        }
        *list = changed;
        Ok(())
    };
    let mut output = report.clone();
    replace(&mut output["process_ids"])?;
    let mut removed = false;
    if let Some(items) = output
        .get_mut("acceptance_items")
        .and_then(Value::as_array_mut)
    {
        for item in items {
            if let Some(list) = item.get_mut("process_ids") {
                replace(list)?;
            }
            let Some(assertions) = item
                .get_mut("scenario")
                .and_then(|s| s.get_mut("assertions"))
                .and_then(Value::as_array_mut)
            else {
                continue;
            };
            let mut drop_claim = false;
            for reference in assertions.iter_mut() {
                let id = reference["process_id"].as_str().ok_or(Error::Patch)?;
                if let Some(change) = repairs.get(id) {
                    match change.as_slice() {
                        [] => {
                            *reference = Value::Null;
                            drop_claim = true;
                        }
                        [one] => reference["process_id"] = json!(one),
                        _ => return Err(Error::Patch),
                    }
                }
            }
            if drop_claim {
                removed = true;
                assertions.retain(|r| !r.is_null());
                if assertions.is_empty() {
                    item.as_object_mut().unwrap().remove("scenario");
                }
                if item["status"] == "passed" {
                    item["status"] = json!("blocked");
                }
            }
        }
    }
    if removed && output["status"] == "passed" {
        output["status"] = json!("blocked");
        output.as_object_mut().unwrap().remove("user_answer");
    }
    validate_report(&output)?;
    Ok(output)
}

/// Return a provider-neutral proposal schema. Runtime validation remains
/// authoritative even for providers that do not implement JSON Schema.
pub fn submission_schema(inspection: bool, abbreviate: bool) -> Value {
    let removals = json!({
        "type":"array","minItems":1,"maxItems":256,"uniqueItems":true,
        "items":{"type":"string","minLength":1,"maxLength":4096},
        "description":"Deleted non-test files covered by this original requirement and current replacement evidence."
    });
    if inspection {
        return json!({
            "type":"object","additionalProperties":false,"required":["observations"],
            "properties":{"observations":{"type":"array","minItems":1,"maxItems":64,"items":{
                "type":"object","additionalProperties":false,"required":["criterion_id","finding","citations"],
                "properties":{
                    "criterion_id":{"type":"string","pattern":"^criterion:[a-f0-9]{64}$"},
                    "removed_paths":removals,
                    "finding":{"type":"string","minLength":1,"maxLength":2048,
                        "description":"Answer the assigned passage directly. The service computes physical line numbers."},
                    "citations":{"type":"array","minItems":1,"maxItems":64,"items":{
                        "type":"object","additionalProperties":false,"required":["path","quote"],
                        "properties":{"path":{"type":"string","minLength":1},
                            "quote":{"type":"string","minLength":1,"maxLength":1024},
                            "start_line":{"type":"integer","minimum":1}}
                    }}
                }
            }}}
        });
    }
    let mut schema: Value = serde_json::from_str(include_str!(
        "../../../../contracts/schemas/verification-report.schema.json"
    ))
    .expect("pinned verification schema");
    let obj = schema.as_object_mut().unwrap();
    obj.remove("$schema");
    obj.remove("title");
    obj.remove("description");
    // Only proposals may carry an assertion shorthand. The stored document
    // must still satisfy the full, versioned schema after resolution.
    if abbreviate {
        schema["required"]
            .as_array_mut()
            .unwrap()
            .retain(|key| *key != "process_ids");
        let item = &mut schema["$defs"]["AcceptanceEvidence"];
        item["required"]
            .as_array_mut()
            .unwrap()
            .retain(|key| key != "requirement");
        item["anyOf"] = json!([
            {"required":["requirement"]},
            {"required":["criterion_id"],"properties":{"criterion_id":{"type":"string"}}},
            {"required":["coverage_id"],"properties":{"coverage_id":{"type":"string"}}}
        ]);
        item["properties"]["requirement"]["description"] = json!(
            "Omit when citing one assigned criterion_id or coverage_id. Otherwise copy the exact original text."
        );
        let full = json!({"$ref":"#/$defs/AssertionReference"});
        let choices = &mut schema["$defs"]["BehaviorScenario"]["properties"]["assertions"];
        choices["items"] = json!({"anyOf":[
            full,
            {"type":"string","pattern":"^E[0-9a-f]{12}$","description":"Exact assertion_refs key from a current execution."},
            {"type":"object","additionalProperties":false,
             "properties":{"test_name":{"type":"string","minLength":1,"maxLength":2048},
              "test_path":{"type":"string","minLength":1},"browser_step":{"type":"integer","minimum":0},
              "process_id":{"type":"string","minLength":1,"maxLength":256}},
             "oneOf":[{"required":["test_name"]},{"required":["browser_step"],"not":{"required":["test_path"]}}],
             "description":"Use a unique observed check name or browser index within the stated process IDs."}
        ]});
    }
    schema["$defs"]["AcceptanceEvidence"]["properties"]["source_passage_ids"] = json!({
        "type":"array","items":{"type":"string","pattern":"^p[1-9][0-9]*$"},
        "uniqueItems":true,"maxItems":256,
        "description":"Original passage labels such as p1. One observation can support several passages."
    });
    schema["$defs"]["AcceptanceEvidence"]["properties"]["removed_paths"] = removals;
    schema["properties"]["source_bindings"] = json!({
        "type":"array","maxItems":256,
        "items":{"type":"array","maxItems":64,"uniqueItems":true,
            "items":{"type":"integer","minimum":0,"maximum":63}},
        "description":"Optional alternative to inline labels. Supply one ordered row per passage using zero-based observation indices. Preserve gaps as empty rows."
    });
    schema
}

/// Only fill omitted text in the proposal. A supplied paraphrase must
/// reach the normal exact-match check unchanged. Never infer by position.
pub(crate) fn expand_requirements(plan: &Plan, proposal: &mut Value) -> Result<()> {
    let Some(items) = proposal
        .get_mut("acceptance_items")
        .and_then(Value::as_array_mut)
    else {
        return Ok(());
    };
    if items.len() > 64 {
        return Err(Error::Report);
    }
    for item in items {
        if item.get("requirement").is_some() {
            continue;
        }
        let text = match (item["criterion_id"].as_str(), item["coverage_id"].as_str()) {
            (Some(id), None) => plan
                .criteria
                .iter()
                .find(|r| r.id == id)
                .map(|r| &r.requirement)
                .or_else(|| {
                    plan.passages
                        .iter()
                        .find(|p| p.criterion_id() == id)
                        .map(|p| &p.text)
                }),
            (None, Some(id)) => plan
                .coverage
                .iter()
                .find(|r| r.id == id)
                .map(|r| &r.requirement),
            _ => None,
        };
        item["requirement"] = json!(text.ok_or(Error::Report)?);
    }
    Ok(())
}

pub fn parse_submission(text: &str) -> Result<Value> {
    let value = zeekagent_domain::strict_json(text).map_err(|_| Error::Report)?;
    if !value.is_object() {
        return Err(Error::Report);
    }
    Ok(value)
}
