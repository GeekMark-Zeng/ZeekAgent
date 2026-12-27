//! Tie replacement coverage to the exact test edited or removed in this turn.
//! A green suite on its own cannot account for tests that no longer run.
use crate::{Issue, Item, Plan, Status, Witness, digest, receipts::Index};
use serde::Serialize;
use serde_json::{Value, json};
use std::collections::{BTreeMap, BTreeSet};

pub(crate) fn test_source(path: &str) -> bool {
    let lower = path.to_ascii_lowercase();
    let name = lower.rsplit('/').next().unwrap_or_default();
    let Some((stem, suffix)) = name.rsplit_once('.') else {
        return false;
    };
    matches!(
        suffix,
        "py" | "js"
            | "cjs"
            | "mjs"
            | "jsx"
            | "ts"
            | "tsx"
            | "go"
            | "rs"
            | "cs"
            | "java"
            | "kt"
            | "rb"
            | "php"
            | "sh"
    ) && (lower
        .split('/')
        .any(|p| matches!(p, "test" | "tests" | "__tests__" | "spec" | "specs" | "e2e"))
        || name.starts_with("test_")
        || crate::javascript::script(name) && name.starts_with("test-")
        || [".test.", ".spec.", "_test.", "_spec."]
            .iter()
            .any(|mark| name.contains(mark))
        || ["test", "tests", "spec"]
            .iter()
            .any(|suffix| stem.ends_with(suffix)))
}

fn sensitive(path: &str) -> bool {
    let lower = path.to_ascii_lowercase();
    let name = lower.rsplit('/').next().unwrap_or_default();
    matches!(
        name,
        "agents.md"
            | "skill.md"
            | "package.json"
            | "pyproject.toml"
            | "dockerfile"
            | "requirements.txt"
    ) || lower.split('/').any(|p| matches!(p, ".zeek" | ".github"))
        || name
            .rsplit_once('.')
            .is_some_and(|(_, s)| matches!(s, "lock" | "db" | "sqlite" | "sqlite3" | "pem" | "key"))
        || lower.split(|c: char| !c.is_ascii_alphanumeric()).any(|p| {
            matches!(
                p,
                "auth"
                    | "authentication"
                    | "authorization"
                    | "security"
                    | "permission"
                    | "permissions"
                    | "credential"
                    | "credentials"
                    | "secret"
                    | "secrets"
                    | "sandbox"
                    | "isolation"
                    | "migration"
                    | "migrations"
                    | "checkpoint"
                    | "checkpoints"
                    | "recovery"
                    | "ownership"
                    | "lease"
                    | "leases"
                    | "database"
                    | "storage"
                    | "payment"
                    | "payments"
                    | "billing"
                    | "deploy"
                    | "deployment"
            )
        })
}

#[derive(Debug, Serialize)]
pub struct TestChange<'a> {
    pub id: String,
    pub path: &'a str,
    pub before: &'a str,
    pub after: Option<&'a str>,
    pub change: &'static str,
}

impl Plan {
    /// Only mandatory, non-shareable positions count against the wire
    /// format: one observation per changed test and one path per deletion.
    pub fn report_limit(&self) -> Option<Issue> {
        if self.previous_versions.len() <= 64 {
            return None;
        }
        let mut tests = 0;
        let mut removed = 0;
        for path in self.previous_versions.keys() {
            if test_source(path) {
                tests += 1;
                if tests > 64 {
                    return Some(Issue::RegressionLimit);
                }
            }
            if !self.snapshot.manifest.contains(path) {
                removed += 1;
                if removed > 256 {
                    return Some(Issue::RemovalLimit);
                }
            }
        }
        None
    }

    pub(crate) fn high_risk_changes(&self) -> bool {
        let mut executable = false;
        let mut existing = false;
        for path in &self.changed_paths {
            let previous = self.previous_versions.contains_key(path);
            if sensitive(path)
                || previous
                    && (test_source(path) || !self.snapshot.manifest.files.contains_key(path))
            {
                return true;
            }
            if !path.rsplit_once('.').is_some_and(|(_, extension)| {
                matches!(
                    extension.to_ascii_lowercase().as_str(),
                    "md" | "rst" | "txt"
                )
            }) {
                executable = true;
                existing |= previous;
            }
        }
        executable && !existing
    }

    pub fn regression_obligations(&self) -> Vec<TestChange<'_>> {
        self.previous_versions
            .iter()
            .filter(|(path, _)| test_source(path))
            .map(|(path, before)| {
                let after = self
                    .snapshot
                    .manifest
                    .files
                    .get(path)
                    .map(|f| f.digest.as_str());
                let hash = digest(&json!({"path":path,"before":before,"after":after}));
                TestChange {
                    id: hash.replacen("sha256:", "test-change:", 1),
                    path,
                    before,
                    after,
                    change: if after.is_some() {
                        "modified"
                    } else {
                        "deleted"
                    },
                }
            })
            .collect()
    }

    /// Keep unchanged and additive snapshots compatible with the original key.
    pub fn evidence_key(&self, fields: &Value) -> String {
        if self.previous_versions.is_empty() {
            digest(fields)
        } else {
            digest(&json!(["prior-inputs/1", self.previous_versions, fields]))
        }
    }
}

fn replacement(row: &Item, plan: &Plan, index: &Index<'_>) -> bool {
    let mut tests = row
        .dependency_paths
        .iter()
        .filter(|path| {
            test_source(path)
                && plan.readable.contains(*path)
                && plan.snapshot.manifest.files.contains_key(*path)
        })
        .peekable();
    if tests.peek().is_none() {
        return false;
    }
    if !plan.requires_process {
        return true;
    }
    // Index only contains validated current receipts cited in this report.
    tests.all(|path| {
        row.process_ids.iter().any(|id| {
            index
                .get(id)
                .is_ok_and(|entry| entry.inputs.files.contains_key(path))
        })
    }) && row.assertions.iter().any(|witness| {
        matches!(witness, Witness::Method { path,.. }
        if test_source(path) && row.dependency_paths.contains(path))
    })
}

pub(crate) fn enforce(
    plan: &Plan,
    index: &Index<'_>,
    items: &mut [Item],
    issues: &mut BTreeSet<Issue>,
) {
    if let Some(reason) = plan.report_limit() {
        issues.insert(reason);
    }
    let mut observed = BTreeMap::<String, Vec<usize>>::new();
    for (i, item) in items.iter().enumerate() {
        if let Some(id) = &item.obligation_id {
            observed.entry(id.clone()).or_default().push(i);
        }
    }
    for change in plan.regression_obligations() {
        let rows = observed.remove(&change.id).unwrap_or_default();
        if let [i] = rows.as_slice()
            && items[*i].status == Status::Passed
            && replacement(&items[*i], plan, index)
        {
            continue;
        }
        issues.insert(Issue::Regression);
        for i in rows {
            items[i].issue(Issue::Regression);
        }
    }
    for &i in observed.values().flatten() {
        items[i].issue(Issue::Regression);
    }
}

pub(crate) fn replaced_deletions<'a>(plan: &'a Plan, items: &[Item]) -> BTreeSet<&'a str> {
    plan.regression_obligations()
        .into_iter()
        .filter_map(|change| {
            (change.after.is_none()
                && items.iter().any(|item| {
                    item.status == Status::Passed && item.obligation_id.as_ref() == Some(&change.id)
                }))
            .then_some(change.path)
        })
        .collect()
}
