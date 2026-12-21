//! A portable archive carries inert declarations and workspace-owned facts.
//! It never carries authorization, secret references or executable processes.
use super::*;
use crate::{
    configuration::document::{self, Revision},
    conversations,
    execution::JobLease,
    memory,
};
use rusqlite::{OptionalExtension, params};
use std::io::Read;
mod apply;
pub(crate) use apply::{import_workspace, publish};

const GROUPS: [&str; 4] = ["configuration", "agents", "skills", "memories"];
const IMPORT: &str = "importWorkspaceDeclarations";
type Files = BTreeMap<String, Vec<u8>>;

fn selected(bundle: &Value, key: &str) -> bool {
    bundle["selection"]
        .as_array()
        .is_some_and(|a| a.iter().any(|v| v == key))
}
fn list<'a>(bundle: &'a Value, key: &str) -> Result<&'a [Value]> {
    let values = bundle[key].as_array().ok_or_else(conflict)?;
    if !selected(bundle, key) && !values.is_empty() {
        return Err(forbidden());
    }
    Ok(values)
}
fn workspace(db: &Connection, id: &str, write: bool) -> Result<Scope> {
    super::super::unlocked(db, id)?;
    let scope = Scope::load(db, Path::new(""), Some(id), write)?;
    let _pins = scope.pin_root()?;
    Ok(scope)
}

fn read(scope: &Scope) -> Result<Revision> {
    let bytes = scope.read(&scope.file("config.yaml"))?;
    Revision::parse(scope.clone(), bytes)
}

fn portable(mut doc: Value) -> Result<Value> {
    let settings = document::selected(&doc["settings"], true)?;
    let mut public = json!({});
    if let Some(mode) = settings.get("harness_mode") {
        public["harness_mode"] = mode.clone();
    }
    for (group, keys) in [
        ("memory", &["retrieval_enabled", "top_k"][..]),
        (
            "context",
            &[
                "automatic_compression",
                "tool_preview_chars",
                "preview_ttl_seconds",
            ][..],
        ),
    ] {
        for key in keys {
            if let Some(v) = settings[group].get(key) {
                public[group][*key] = v.clone();
            }
        }
    }
    // A source cannot activate extraction, route tools, grant permissions,
    // redirect searches, or select any of the destination's credentials.
    doc["settings"] = public;
    for entry in doc["providers"]
        .as_object_mut()
        .ok_or_else(conflict)?
        .values_mut()
    {
        entry["enabled"] = json!(false);
        entry["id"] = Value::Null;
        entry["definition"]["credential_ref"] = Value::Null;
        if entry["definition"]["embedding_profile"].is_object() {
            entry["definition"]["embedding_profile"]["credential_ref"] = Value::Null;
        }
        if let Some(definition) = entry["definition"].as_object_mut() {
            for key in ["sdk_runtime_ref", "cloud_identity"] {
                definition.remove(key);
            }
        }
    }
    Ok(doc)
}

fn merged(original: &Revision, incoming: &Value) -> Result<Value> {
    let decoded = Revision::parse(original.scope.clone(), Some(yaml::encode(incoming)?))?;
    let safe = portable(decoded.doc)?;
    let mut next = original.doc.clone();
    for key in ["settings", "providers"] {
        let current = next[key].as_object_mut().ok_or_else(conflict)?;
        for (name, value) in safe[key].as_object().ok_or_else(conflict)? {
            if current.get(name).is_some_and(|v| v != value) {
                return Err(conflict().details(json!({"category":"configuration","field":name})));
            }
            current.insert(name.clone(), value.clone());
        }
    }
    // Reject a definition that requires its original, nonportable identity.
    Revision::parse(original.scope.clone(), Some(yaml::encode(&next)?))?;
    Ok(next)
}

fn assets(
    scope: &Scope,
    entry: &Entry,
    files: &mut Files,
    exec: &mut BTreeSet<String>,
    left: &mut u64,
) -> Result<Value> {
    let path = entry.relative_path.as_deref().ok_or_else(conflict)?;
    let root = path.strip_suffix("/SKILL.md").ok_or_else(conflict)?;
    let current = scope.assets(root, &mut 10000)?;
    if entry.value["resource_paths"] != json!(current) {
        return Err(conflict());
    }
    let mut descriptors = vec![];
    let prefix = &digest(&json!(entry.id()))?[7..39];
    for relative in std::iter::once("SKILL.md").chain(current.iter().map(String::as_str)) {
        let target = format!("{root}/{relative}");
        let (disk, _handles) = scope.parent(&target, false)?.ok_or_else(conflict)?;
        let handle = files::open_regular(&disk)?.ok_or_else(conflict)?;
        let meta = handle.metadata().map_err(|_| forbidden())?;
        *left = left.checked_sub(meta.len()).ok_or_else(too_large)?;
        let mut bytes = vec![];
        handle
            .take(meta.len().saturating_add(1))
            .read_to_end(&mut bytes)
            .map_err(|_| forbidden())?;
        let hash = files::hash(Some(&bytes));
        if bytes.len() as u64 != meta.len() || relative == "SKILL.md" && hash != entry.digest() {
            return Err(conflict());
        }
        let path = format!("skills/{prefix}/{relative}");
        #[cfg(unix)]
        let executable = {
            use std::os::unix::fs::MetadataExt;
            meta.mode() & 0o111 != 0
        };
        #[cfg(not(unix))]
        let executable = false;
        if executable {
            exec.insert(path.clone());
        }
        descriptors.push(
            json!({"path":path,"digest":hash,"byte_length":bytes.len(),"executable":executable}),
        );
        if files.insert(path, bytes).is_some() {
            return Err(conflict());
        }
    }
    Ok(json!(descriptors))
}

pub(crate) fn export_workspace(
    db: &Connection,
    id: &str,
    bundle: &mut Value,
    files: &mut Files,
    exec: &mut BTreeSet<String>,
) -> Result<()> {
    let scope = workspace(db, id, false)?;
    let mut left = crate::settings::read(db)?["exports"]["max_bytes"]
        .as_u64()
        .ok_or_else(conflict)?;
    if bundle["workspace"]["id"] != id {
        return Err(forbidden());
    }
    if selected(bundle, "configuration") {
        bundle["configuration"] = portable(read(&scope)?.doc)?;
        bundle["diagnostics"].as_array_mut().ok_or_else(conflict)?.push(diagnostic(
            "portable_provider_credentials_removed","info",
            "Provider credentials and activation are excluded. Configure them at the destination.",json!({})));
    }
    for (key, kind) in [("agents", "agent"), ("skills", "skill")] {
        if !selected(bundle, key) {
            continue;
        }
        let mut rows = vec![];
        for row in catalog::load(db, kind, Some(id))?
            .into_values()
            .filter(|v| v.owner == id && v.exists() && v.layer != "plugin")
        {
            let raw = scope
                .read(row.relative_path.as_deref().ok_or_else(conflict)?)?
                .ok_or_else(conflict)?;
            if row.digest() != files::hash(Some(&raw)) {
                return Err(conflict());
            }
            let mut next = json!({"source_id":row.id(),"qualified_name":row.value["source"]["qualified_name"],
                "enabled":row.value["enabled"],"definition":row.value["definition"]});
            if kind == "skill" {
                next["files"] = assets(&scope, &row, files, exec, &mut left)?;
            } else {
                // Export the behavior, not a pointer to the original model.
                next["definition"]
                    .as_object_mut()
                    .ok_or_else(conflict)?
                    .remove("model_ref");
            }
            left = left
                .checked_sub(serde_json::to_vec(&next)?.len() as u64)
                .ok_or_else(too_large)?;
            rows.push(next);
        }
        bundle[key] = json!(rows);
    }
    if selected(bundle, "memories") {
        bundle["memories"] = json!(memory::transfer::portable(db, id, left)?);
    }
    Ok(())
}

fn token(transfer: &str, source: &str) -> Result<String> {
    Ok(digest(&json!({"import_job":transfer,"source_id":source}))?[31..39].to_owned())
}

pub(crate) fn preview_import(
    db: &Connection,
    id: &str,
    bundle: &Value,
    transfer: &str,
    policy: &str,
) -> Result<Value> {
    let scope = workspace(db, id, true)?;
    if !matches!(policy, "reject" | "rename") || transfer.is_empty() {
        return Err(conflict());
    }
    let mut names = json!({});
    if selected(bundle, "configuration") {
        let original = read(&scope)?;
        merged(&original, &bundle["configuration"])?;
        names["_configuration_base_digest"] = json!(original.digest);
    }
    for (key, kind) in [("agents", "agent"), ("skills", "skill")] {
        if !selected(bundle, key) {
            continue;
        }
        let mut taken = catalog::load(db, kind, Some(id))?
            .into_values()
            .filter(|row| row.owner == id && !row.deleted && row.layer != "plugin")
            .map(|row| row.name.to_ascii_lowercase())
            .collect::<BTreeSet<_>>();
        let incoming = list(bundle, key)?;
        if incoming.len() > 256 {
            return Err(too_large());
        }
        for row in incoming {
            let source = field(row, "source_id")?;
            if names.get(source).is_some() || source == "_configuration_base_digest" {
                return Err(conflict());
            }
            let declaration = if kind == "skill" {
                skills::normalized(row["definition"].clone())?
            } else {
                agents::resolve(&agents::normalized(row["definition"].clone())?)?
            };
            let mut name = field(&declaration, "name")?.to_owned();
            if taken.contains(&name.to_ascii_lowercase()) && policy == "rename" {
                let stem = name.chars().take(42).collect::<String>();
                name = format!(
                    "{}-import-{}",
                    stem.trim_end_matches('-'),
                    token(transfer, source)?
                );
            }
            files::normal(&name)?;
            if !taken.insert(name.to_ascii_lowercase()) {
                return Err(conflict().details(json!({"category":key,"name":name})));
            }
            names[source] = json!(name);
        }
    }
    Ok(names)
}
