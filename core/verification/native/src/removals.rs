//! Deletions are change records, never current inputs. A reviewer must put
//! each original path on an observation tied to a real source requirement.
use crate::{Error, Issue, Item, Plan, Result, SourceBinding, Status, regression::test_source};
use serde_json::Value;
use std::collections::{BTreeMap, BTreeSet};

/// Internal configured checks supplement the user's instructions. They
/// cannot be the sole source that accounts for a removed file.
pub const PROJECT_CHECK_PREFIX: &str = "project-check/";

impl Plan {
    /// The store admits only continuous changes with a verified preimage.
    /// Test deletions keep their separate, stricter regression obligations.
    pub fn removed_files(&self) -> BTreeMap<&str, &str> {
        self.previous_versions
            .iter()
            .filter(|(path, _)| !self.snapshot.manifest.contains(path) && !test_source(path))
            .map(|(path, digest)| (path.as_str(), digest.as_str()))
            .collect()
    }
}

type Claims = BTreeMap<usize, BTreeSet<String>>;

/// Item-local removal links are proposal data, like source passage labels.
/// Keep the public report schema unchanged. The assessment signs the links.
pub(super) fn take(proposal: &mut Value) -> Result<Claims> {
    let mut result = Claims::new();
    let mut unique = BTreeSet::new();
    let Some(items) = proposal
        .get_mut("acceptance_items")
        .and_then(Value::as_array_mut)
    else {
        return Ok(result);
    };
    for (index, item) in items.iter_mut().enumerate() {
        let Some(paths) = item
            .as_object_mut()
            .and_then(|obj| obj.remove("removed_paths"))
        else {
            continue;
        };
        let paths: Vec<String> = serde_json::from_value(paths).map_err(|_| Error::Report)?;
        if paths.is_empty()
            || paths.len() > 256
            || paths
                .iter()
                .any(|p| !crate::path(p) || !unique.insert(p.clone()))
        {
            return Err(Error::Report);
        }
        result.insert(index, paths.into_iter().collect());
    }
    Ok(result)
}

pub(super) fn verify(
    plan: &Plan,
    removed: &BTreeMap<&str, &str>,
    bindings: &[SourceBinding],
    affected: &BTreeSet<String>,
    items: &mut [Item],
    claims: Claims,
) -> BTreeSet<String> {
    let mut verified = BTreeSet::new();
    for (index, paths) in claims {
        let row = &mut items[index];
        let current = row.dependency_paths.iter().any(|path| {
            plan.readable.contains(path) && plan.snapshot.manifest.files.contains_key(path)
        });
        let original = bindings
            .iter()
            .zip(&plan.passages)
            .any(|(binding, passage)| {
                binding.observations.contains(&index)
                    && !passage.input_id.starts_with(PROJECT_CHECK_PREFIX)
                    && passage.text == row.requirement
                    && row
                        .criterion_id
                        .as_deref()
                        .is_none_or(|id| id == binding.criterion_id)
            });
        let witnessed = if plan.requires_process {
            !row.assertions.is_empty() && !row.process_ids.is_empty()
        } else {
            paths.iter().all(|path| {
                path.rsplit_once('.').is_some_and(|(_, ext)| {
                    matches!(ext.to_ascii_lowercase().as_str(), "md" | "rst" | "txt")
                })
            }) && !row.citations.is_empty()
        };
        if row.status != Status::Passed
            || !plan.observer.independent_of(&plan.developer)
            || !original
            || !current
            || !witnessed
            || paths
                .iter()
                .any(|p| !removed.contains_key(p.as_str()) || !affected.contains(p))
        {
            row.issue(Issue::UncoveredChange);
            continue;
        }
        verified.extend(paths.iter().cloned());
        row.removed_paths = paths;
    }
    verified
}
