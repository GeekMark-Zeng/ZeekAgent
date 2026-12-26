//! A validation command can freeze a whole directory, while the evidence
//! contract names each file. Expand only explicit, authenticated directory
//! inputs, preserving the exact file checks used by full reports.
use super::{BTreeMap, BTreeSet, Facts, Index, Plan, Value, json};

const MAX_FILES: usize = 1024;
const MAX_ITEM_FILES: usize = 256;
const MAX_EXPANSION_BYTES: usize = 2 * 1024 * 1024;

struct Group<'a> {
    files: Vec<&'a str>,
    receipts: BTreeSet<&'a str>,
}

fn expand(
    values: &Value,
    groups: &BTreeMap<&str, Group<'_>>,
    processes: &Value,
    limit: usize,
    remaining: &mut usize,
) -> Option<Option<Value>> {
    let declared = values.as_array().filter(|a| a.len() <= limit)?;
    let mut seen = BTreeSet::new();
    let mut result = BTreeSet::new();
    let mut modified = false;
    for value in declared {
        let key = value.as_str()?;
        if !seen.insert(key) {
            return None;
        }
        if let Some(group) = groups.get(key) {
            let matching = processes
                .as_array()?
                .iter()
                .any(|id| id.as_str().is_some_and(|id| group.receipts.contains(id)));
            if !matching {
                return None;
            }
            modified = true;
            for path in &group.files {
                *remaining = remaining.checked_sub(path.len() + 3)?;
                result.insert(*path);
            }
        } else {
            result.insert(key);
        }
        if result.len() > limit {
            return None;
        }
    }
    Some(modified.then(|| json!(result)))
}

pub(super) fn bind(plan: &Plan, facts: &Facts, report: &mut Value) -> Option<()> {
    if !plan.requires_process || !plan.isolated || plan.snapshot.manifest.directories.is_empty() {
        return None;
    }
    let declared = report["dependency_paths"]
        .as_array()
        .filter(|a| a.len() <= MAX_FILES)?;
    let manifest = &plan.snapshot.manifest;
    let folders = declared
        .iter()
        .filter_map(Value::as_str)
        .filter(|p| manifest.directories.contains(*p))
        .collect::<BTreeSet<_>>();
    if folders.is_empty() || plan.validate().is_err() {
        return None;
    }
    let ids = report["process_ids"]
        .as_array()
        .filter(|ids| ids.len() <= 256)?
        .iter()
        .map(Value::as_str)
        .collect::<Option<Vec<_>>>()?;
    let index = Index::build(plan, facts, &ids);
    let mut groups = BTreeMap::new();
    let mut remaining = MAX_EXPANSION_BYTES;
    for dir in folders {
        let mut selected = None;
        let mut receipts = BTreeSet::new();
        for process in &facts.processes {
            if !process.input_paths.iter().any(|p| p == dir) {
                continue;
            }
            let Ok(proof) = index.get(&process.process_id) else {
                continue;
            };
            // Index verifies every current leaf, its digest and permission.
            // A parent directory inferred from individual inputs is insufficient.
            if selected.is_none() {
                let files = proof
                    .inputs
                    .files
                    .keys()
                    .map(String::as_str)
                    .filter(|path| crate::covers(dir, path))
                    .take(MAX_FILES + 1)
                    .collect::<Vec<_>>();
                if files.is_empty() || files.len() > MAX_FILES {
                    return None;
                }
                selected = Some(files);
            }
            receipts.insert(process.process_id.as_str());
        }
        groups.insert(
            dir,
            Group {
                files: selected?,
                receipts,
            },
        );
    }
    let top = expand(
        &report["dependency_paths"],
        &groups,
        &report["process_ids"],
        MAX_FILES,
        &mut remaining,
    )??;
    let mut replacements = Vec::new();
    let items = report["acceptance_items"]
        .as_array()
        .filter(|items| items.len() <= 64)?;
    for (i, item) in items.iter().enumerate() {
        if let Some(paths) = expand(
            &item["dependency_paths"],
            &groups,
            &item["process_ids"],
            MAX_ITEM_FILES,
            &mut remaining,
        )? {
            replacements.push((i, paths));
        }
    }
    // A frozen directory can appear only in the aggregate index. Preserve
    // each item's explicit subset without adding other files from that tree.
    report["dependency_paths"] = top;
    for (i, paths) in replacements {
        report["acceptance_items"][i]["dependency_paths"] = paths;
    }
    Some(())
}
