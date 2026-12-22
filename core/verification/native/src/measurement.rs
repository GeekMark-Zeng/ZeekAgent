//! Select only an explicit, named benchmark from the owning development
//! invocation. The original process stays authoritative; no synthetic run is recorded.
use crate::{
    Facts, Plan, ProcessReceipt, Role, TestIndex, command::python_arguments, receipts::binding,
};
use regex::Regex;
use serde::{Deserialize, Serialize};
use serde_json::Value;
use std::collections::BTreeSet;
use std::sync::LazyLock;

#[derive(Clone, Debug, Serialize, Deserialize, Eq, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Measurement {
    pub process_id: String,
    pub validation_snapshot_digest: String,
    pub reused_measurement: bool,
    pub new_process_started: bool,
}

pub fn named_measurement(request: &Value) -> bool {
    selectors(request).is_some()
}

pub fn benchmark_name(name: &str) -> bool {
    static MEASURE: LazyLock<Regex> = LazyLock::new(|| {
        Regex::new(r"(?i)(?:^|_)(?:bench(?:mark)?s?|throughput|load_test|performance)(?:_|$)")
            .unwrap()
    });
    MEASURE.is_match(name)
}

fn selectors(request: &Value) -> Option<Vec<&str>> {
    if !matches!(request["program"].as_str(), Some("python" | "python3"))
        || !request["command"].is_null()
    {
        return None;
    }
    let args = request["argv"]
        .as_array()?
        .iter()
        .map(Value::as_str)
        .collect::<Option<Vec<_>>>()?;
    let args = args.strip_prefix(&["-B"]).unwrap_or(&args);
    let args = args.strip_prefix(&["-m", "unittest"])?;
    if !matches!(args.first(), Some(&"-v" | &"--verbose")) || !(2..=129).contains(&args.len()) {
        return None;
    }
    let selected = &args[1..];
    if selected.iter().any(|key| {
        !key.split('.').all(|part| {
            part.chars()
                .next()
                .is_some_and(|first| first == '_' || first.is_alphabetic())
                && part.chars().all(|ch| ch == '_' || ch.is_alphanumeric())
        }) || !benchmark_name(key.rsplit('.').next().unwrap_or_default())
    }) {
        return None;
    }
    Some(selected.to_vec())
}

fn same_command(issued: &Value, requested: &Value) -> bool {
    if issued == requested {
        return true;
    }
    let (Some(_), Some(_)) = (
        issued["timeout_seconds"].as_u64(),
        requested["timeout_seconds"].as_u64(),
    ) else {
        return false;
    };
    let mut replay = issued.clone();
    replay["timeout_seconds"] = requested["timeout_seconds"].clone();
    replay == *requested
}

pub fn reuse_measurement(
    plan: &Plan,
    facts: &Facts,
    request: &Value,
    inputs: &[String],
    environment: &str,
    remeasure: Option<&str>,
) -> Option<Measurement> {
    plan.validate().ok()?;
    let selected = selectors(request)?;
    if !plan.isolated
        || plan.observer.role != Role::Developer
        || plan.observer != plan.developer
        || plan.snapshot.environment_digest != environment
    {
        return None;
    }
    let expected = plan.snapshot.manifest.project(inputs)?.digest();
    let mut rows: Vec<&ProcessReceipt> = facts
        .processes
        .iter()
        .filter(|entry| {
            entry.scope == plan.scope
                && entry.actor == plan.observer
                && entry.input_digest == expected
                && entry.environment_digest == environment
        })
        .collect();
    rows.sort_by_key(|row| std::cmp::Reverse(row.sequence));
    let mut unique = BTreeSet::new();
    if rows.iter().any(|row| !unique.insert(row.sequence)) {
        return None;
    }
    let record = rows
        .into_iter()
        .take(32)
        .find(|row| same_command(&row.arguments, request))?;
    if !record.successful()
        || remeasure == Some(record.process_id.as_str())
        || record.input_paths != inputs
        || python_arguments(record).is_none()
        || facts
            .processes
            .iter()
            .filter(|r| r.operation_id == record.operation_id || r.process_id == record.process_id)
            .count()
            != 1
    {
        return None;
    }
    let elapsed = record.elapsed_ms?;
    if elapsed == 0 {
        return None;
    }
    for candidate in [&record.arguments, request] {
        if let Some(limit) = candidate.get("timeout_seconds").filter(|n| !n.is_null())
            && elapsed >= limit.as_u64()?.checked_mul(1000)?
        {
            return None;
        }
    }
    let closed = binding(plan, facts, record).ok()?;
    let observed = TestIndex::observe(record, &closed, facts, None);
    let methods = observed.passed();
    if methods.is_empty()
        || !selected.iter().all(|prefix| {
            methods.iter().any(|name| {
                *name == *prefix
                    || name
                        .strip_prefix(prefix)
                        .is_some_and(|tail| tail.starts_with('.'))
            })
        })
        || methods.iter().any(|name| {
            !selected.iter().any(|prefix| {
                *name == *prefix
                    || name
                        .strip_prefix(prefix)
                        .is_some_and(|tail| tail.starts_with('.'))
            })
        })
    {
        return None;
    }
    Some(Measurement {
        process_id: record.process_id.clone(),
        validation_snapshot_digest: expected,
        reused_measurement: true,
        new_process_started: false,
    })
}
