//! The manifest is untrusted even when it came from a job artifact. Check
//! the complete portable graph, file set and selection before any publication.
use super::*;
use crate::configuration::validate_api;

pub(super) fn decode(files: &Files, modes: &Modes) -> Result<Value> {
    let raw = files.get("workspace.json").ok_or_else(invalid)?;
    let text = std::str::from_utf8(raw).map_err(|_| invalid())?;
    let bundle = zeekagent_domain::strict_json(text).map_err(|_| invalid())?;
    verify(&bundle, files, modes)?;
    Ok(bundle)
}

pub(super) fn exact(value: &Value, keys: &[&str]) -> Result<()> {
    if value
        .as_object()
        .is_none_or(|obj| obj.keys().any(|k| !keys.contains(&k.as_str())))
    {
        return Err(invalid());
    }
    Ok(())
}

fn check_file(item: &Value, bytes: &[u8]) -> Result<()> {
    if item["byte_length"].as_u64() != Some(bytes.len() as u64)
        || field(item, "digest")? != sha(bytes)
    {
        return Err(invalid());
    }
    Ok(())
}

fn skill(item: &Value, files: &Files, modes: &Modes, used: &mut BTreeSet<String>) -> Result<()> {
    let mut root = None;
    let mut entry = false;
    for file in list(item, "files")? {
        exact(file, &["path", "digest", "byte_length", "executable"])?;
        let name = field(file, "path")?;
        let sub = name.strip_prefix("skills/").ok_or_else(invalid)?;
        let (folder, path) = sub.split_once('/').ok_or_else(invalid)?;
        if folder.is_empty()
            || root.is_some_and(|r| r != folder)
            || !used.insert(name.to_owned())
            || file["executable"].as_bool() != Some(modes.contains(name))
        {
            return Err(invalid());
        }
        root = Some(folder);
        entry |= path == "SKILL.md";
        check_file(file, files.get(name).ok_or_else(invalid)?)?;
    }
    if !entry {
        return Err(invalid());
    }
    Ok(())
}

pub(super) fn verify(bundle: &Value, files: &Files, modes: &Modes) -> Result<()> {
    exact(
        bundle,
        &[
            "format",
            "captured_at",
            "selection",
            "workspace",
            "configuration",
            "sessions",
            "agents",
            "memories",
            "workflows",
            "skills",
            "artifacts",
            "diagnostics",
        ],
    )?;
    if bundle["format"] != "zeek.workspace/1" || list(bundle, "selection")?.is_empty() {
        return Err(invalid());
    }
    validate_api("Workspace", &bundle["workspace"])?;
    validate_api("WorkspaceExport", &json!({"selection":bundle["selection"]}))?;
    time::OffsetDateTime::parse(
        field(bundle, "captured_at")?,
        &time::format_description::well_known::Rfc3339,
    )
    .map_err(|_| invalid())?;
    let source = field(&bundle["workspace"], "id")?;
    let mut referred = BTreeSet::from([String::from("workspace.json")]);
    let mut names = BTreeSet::new();
    if !bundle["configuration"].is_null()
        && (!bundle["configuration"].is_object() || !selected(bundle, "configuration"))
    {
        return Err(invalid());
    }
    for key in ["agents", "memories", "sessions", "workflows", "skills"] {
        if !list(bundle, key)?.is_empty() && !selected(bundle, key) {
            return Err(invalid());
        }
    }
    for (key, schema) in [
        ("agents", "AgentDefinition"),
        ("skills", "SkillDefinition"),
        ("workflows", "WorkflowDocument"),
    ] {
        for item in list(bundle, key)? {
            let id = field(item, "source_id")?;
            if !names.insert(id) {
                return Err(invalid());
            }
            field(item, "qualified_name")?;
            if key == "workflows" {
                exact(item, &["source_id", "qualified_name", "document"])?;
                validate_api(schema, &item["document"])?;
            } else {
                if key == "skills" {
                    exact(
                        item,
                        &[
                            "source_id",
                            "qualified_name",
                            "definition",
                            "enabled",
                            "files",
                        ],
                    )?;
                    skill(item, files, modes, &mut referred)?;
                } else {
                    exact(
                        item,
                        &["source_id", "qualified_name", "definition", "enabled"],
                    )?;
                }
                if !item["enabled"].is_boolean() {
                    return Err(invalid());
                }
                validate_api(schema, &item["definition"])?;
            }
        }
    }
    let mut memories = BTreeSet::new();
    for item in list(bundle, "memories")? {
        validate_api("Memory", item)?;
        if !memories.insert(field(item, "id")?)
            || item["scope"] != "workspace"
            || item["scope_id"] != source
        {
            return Err(invalid());
        }
    }
    let mut assets = BTreeSet::new();
    for item in list(bundle, "artifacts")? {
        validate_api("Artifact", item)?;
        if !selected(bundle, "sessions")
            || !assets.insert(field(item, "id")?)
            || item["status"] != "ready"
        {
            return Err(invalid());
        }
        let name = format!(
            "artifacts/{}",
            field(item, "digest")?
                .strip_prefix("sha256:")
                .ok_or_else(invalid)?
        );
        check_file(item, files.get(&name).ok_or_else(invalid)?)?;
        referred.insert(name);
    }
    if files.keys().ne(referred.iter())
        || modes
            .iter()
            .any(|key| !key.starts_with("skills/") || !files.contains_key(key))
    {
        return Err(invalid());
    }
    for item in list(bundle, "diagnostics")? {
        validate_api("Diagnostic", item)?;
    }
    graph::validate(bundle, &assets, names)
}
