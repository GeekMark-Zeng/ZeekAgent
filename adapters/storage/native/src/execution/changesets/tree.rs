//! Compare frozen manifests. Only a unique matching source and destination
//! count as a rename. Directory dependencies use complete path components.
use crate::execution::{self, conflict, field};
use crate::{
    Error, Result, artifacts,
    conversations::{digest, exports::Generated},
};
use rusqlite::Connection;
use serde_json::{Value, json};
use std::{
    collections::{BTreeMap, BTreeSet},
    path::Path,
};
use zeekagent_models::client::Cancellation;

type States = BTreeMap<String, Value>;
type DiffList = Vec<(String, Generated)>;
fn invalid() -> Error {
    conflict("The comparison manifest could not be verified.")
}
fn parents(path: &str) -> impl Iterator<Item = &str> {
    path.match_indices('/').map(|(i, _)| &path[..i])
}

pub(in crate::execution) fn nodes(manifest: &Value, skip_archived: bool) -> Result<States> {
    let excluded = |path: &str| {
        skip_archived
            && path
                .split('/')
                .any(|part| part.eq_ignore_ascii_case(".zeek"))
    };
    let mut map = States::new();
    let dir = || json!({"kind":"directory","digest":null,"byte_length":null,"executable":null});
    for value in manifest["directories"].as_array().ok_or_else(invalid)? {
        let name = value.as_str().ok_or_else(invalid)?;
        if excluded(name) {
            continue;
        }
        execution::copies::path_key(name)?;
        if map.insert(name.to_owned(), dir()).is_some() {
            return Err(invalid());
        }
    }
    for file in manifest["files"].as_array().ok_or_else(invalid)? {
        let name = field(file, "path")?;
        if excluded(name) {
            continue;
        }
        execution::copies::path_key(name)?;
        let node = json!({"kind":"file","digest":file["digest"],"byte_length":file["byte_length"],
            "executable":file["executable"]});
        if map.insert(name.to_owned(), node).is_some() {
            return Err(invalid());
        }
    }
    let required: BTreeSet<_> = map
        .keys()
        .flat_map(|k| parents(k).map(str::to_owned))
        .collect();
    for name in required {
        if map.entry(name).or_insert_with(dir)["kind"] != "directory" {
            return Err(invalid());
        }
    }
    Ok(map)
}

fn unique<'a>(current: &'a States, other: &States) -> BTreeMap<&'a str, Option<&'a str>> {
    let mut found = BTreeMap::new();
    for (name, node) in current {
        if !other.contains_key(name)
            && let Some(hash) = node["digest"].as_str()
        {
            found
                .entry(hash)
                .and_modify(|x| *x = None)
                .or_insert(Some(name.as_str()));
        }
    }
    found
}

fn links(entries: &mut [Value]) -> Result<()> {
    let mut children: BTreeMap<String, Vec<String>> = BTreeMap::new();
    let mut folders: BTreeMap<String, String> = BTreeMap::new();
    for item in entries.iter() {
        let path = field(item, "path")?;
        let id = field(item, "id")?;
        if item["after_state"]["kind"] == "directory" {
            folders.insert(path.to_owned(), id.to_owned());
        }
        for parent in parents(item["old_path"].as_str().unwrap_or(path)) {
            children.entry(parent.into()).or_default().push(id.into());
        }
    }
    for item in entries {
        let path = field(item, "path")?;
        let mut deps = BTreeSet::new();
        if !item["after_state"].is_null() {
            deps.extend(parents(path).filter_map(|folder| folders.get(folder).cloned()));
        }
        if item["before_state"]["kind"] == "directory" && item["after_state"]["kind"] != "directory"
        {
            deps.extend(children.remove(path).unwrap_or_default());
        }
        item["dependency_file_ids"] = json!(deps);
    }
    Ok(())
}

fn bytes(root: &Path, item: &Value, bound: u64) -> Result<Vec<u8>> {
    if item["kind"] != "file" {
        return Ok(vec![]);
    }
    artifacts::load_blob(
        root,
        field(item, "digest")?,
        item["byte_length"].as_u64().ok_or_else(invalid)?,
        bound,
    )
}

fn binary(text: &[u8]) -> bool {
    std::str::from_utf8(text).is_err() || text.iter().any(|v| *v < 32 && !b"\n\t\r".contains(v))
}

fn diff(item: &mut Value, old: &[u8], new: &[u8], settings: &Value) -> Result<Option<Vec<u8>>> {
    let limit = settings["max_diff_bytes"].as_u64().ok_or_else(invalid)?;
    let lines = settings["max_diff_lines"].as_u64().ok_or_else(invalid)?;
    let reason = if item["binary"] == true {
        "binary"
    } else if item["before_hash"] == item["after_hash"] {
        "metadata_only"
    } else if (old.len() + new.len()) as u64 > limit {
        "size_limit"
    } else {
        let left = std::str::from_utf8(old)
            .map_err(|_| invalid())?
            .split_inclusive('\n')
            .collect::<Vec<_>>();
        let right = std::str::from_utf8(new)
            .map_err(|_| invalid())?
            .split_inclusive('\n')
            .collect::<Vec<_>>();
        if (left.len() + right.len()) as u64 > lines {
            "line_limit"
        } else if let Some(script) = execution::comparison::compare(&left, &right) {
            let path = field(item, "path")?;
            let before = item["old_path"].as_str().unwrap_or(path);
            let output = script
                .unified_diff()
                .header(&format!("a/{before}"), &format!("b/{path}"))
                .to_string();
            if output.len() as u64 <= limit {
                return Ok(Some(output.into_bytes()));
            }
            "size_limit"
        } else {
            "line_limit"
        }
    };
    item["diff_omitted_reason"] = json!(reason);
    Ok(None)
}

pub(crate) fn changes(
    root: &Path,
    reference: &Value,
    proposal: &Value,
    settings: &Value,
    name: Option<&str>,
    stop: &Cancellation,
) -> Result<(Vec<Value>, DiffList)> {
    let hash = field(reference, "digest")?;
    let size = reference["byte_length"].as_u64().ok_or_else(invalid)?;
    let baseline = artifacts::load_blob(root, hash, size, size)?;
    let old = nodes(
        &serde_json::from_slice(&baseline)?,
        reference["frozen_profile_metadata"] == true,
    )?;
    let new = nodes(proposal, false)?;
    let removed = unique(&old, &new);
    let added = unique(&new, &old);
    let mut renames = BTreeMap::new();
    for (hash, entry) in removed {
        if let (Some(original), Some(Some(dest))) = (entry, added.get(hash)) {
            renames.insert(*dest, original);
        }
    }
    let renamed: BTreeSet<_> = renames.values().copied().collect();
    let mut result = vec![];
    let mut outputs = vec![];
    let max = settings["max_file_bytes"].as_u64().ok_or_else(invalid)?;
    for path in old.keys().chain(new.keys()).collect::<BTreeSet<_>>() {
        if stop.cancelled() {
            return Err(invalid());
        }
        if renamed.contains(path.as_str()) || old.get(path) == new.get(path) {
            continue;
        }
        let prior_path = renames.get(path.as_str()).copied();
        let left = old.get(prior_path.unwrap_or(path)).unwrap_or(&Value::Null);
        let right = new.get(path).unwrap_or(&Value::Null);
        let kind = if prior_path.is_some() {
            "rename"
        } else if left.is_null() {
            "add"
        } else if right.is_null() {
            "delete"
        } else {
            "modify"
        };
        let a = bytes(root, left, max)?;
        let b = bytes(root, right, max)?;
        let key = digest(&json!({"path":path,"old_path":prior_path,"before":left,"after":right}))?;
        let file_id = format!("change_{}", &key[7..]);
        let mut item = json!({"id":file_id,"path":path,"old_path":prior_path,"kind":kind,
            "before_hash":left["digest"],"after_hash":right["digest"],"binary":binary(&a)||binary(&b),
            "before_state":left,"after_state":right,"dependency_file_ids":[],
            "diff_artifact_id":null,"before_artifact_id":null,"after_artifact_id":null,"diff_omitted_reason":null});
        if let Some(id) = name
            && let Some(data) = diff(&mut item, &a, &b, settings)?
        {
            let hash = digest(&json!([id, file_id, "diff"]))?;
            let attachment = format!("artifact_{}", &hash[7..]);
            item["diff_artifact_id"] = json!(attachment);
            outputs.push((
                attachment,
                Generated::prepare(
                    root,
                    &data,
                    "text/x-diff",
                    "change.diff",
                    settings["max_diff_bytes"].as_u64().ok_or_else(invalid)?,
                )?,
            ));
        }
        result.push(item);
    }
    links(&mut result)?;
    Ok((result, outputs))
}

pub(super) fn attach(
    db: &Connection,
    entries: &mut [Value],
    base: &str,
    proposal: &str,
) -> Result<()> {
    let mut q=db.prepare_cached("SELECT a.id FROM zeek_artifacts a
      JOIN zeek_retention_pins p ON p.target_kind='artifact' AND p.owner_kind='snapshot' AND p.target_id=a.id
        AND p.owner_id=?1 WHERE json_extract(a.snapshot_json,'$.origin.snapshot_id')=?1
          AND json_extract(a.snapshot_json,'$.digest')=?2 ORDER BY a.id LIMIT 1")?;
    for item in entries {
        for (id, hash, value) in [
            (base, "before_hash", "before_artifact_id"),
            (proposal, "after_hash", "after_artifact_id"),
        ] {
            if let Some(key) = item[hash].as_str() {
                item[value] = json!(q.query_row([id, key], |r| r.get::<_, String>(0))?);
            }
        }
    }
    Ok(())
}
