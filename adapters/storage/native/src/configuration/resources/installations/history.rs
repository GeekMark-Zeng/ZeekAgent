//! A retained package is not a new execution authorization. Rebind only
//! reviewed bytes. Workflows still require their own compilation and enable.
use super::*;
use crate::history::retained;
use std::path::Component as Part;

fn flag(v: &Value) -> Result<bool> {
    match v {
        Value::Bool(v) => Ok(*v),
        v if v == 1 => Ok(true),
        v if v == 0 => Ok(false),
        _ => Err(conflict()),
    }
}
fn payload(v: &Value, k: &str) -> Result<Value> {
    zeekagent_domain::strict_json(field(v, k)?).map_err(|_| conflict())
}
fn path(root: &Path, owner: &str, leaf: &str) -> Result<PathBuf> {
    files::normal(leaf)?;
    let scope = if owner.is_empty() { "user" } else { owner };
    files::normal(scope)?;
    Ok(root.join("plugins").join(scope).join(leaf))
}
fn leaf(raw: &str) -> Result<&str> {
    let original = Path::new(raw);
    if !original.is_absolute()
        || original
            .components()
            .any(|part| matches!(part, Part::ParentDir))
    {
        return Err(conflict());
    }
    original
        .file_name()
        .and_then(|s| s.to_str())
        .ok_or_else(conflict)
}

fn verify(root: &Path, expected: &str, modes: &BTreeSet<String>, limits: &Limits) -> Result<Value> {
    let mut source = Scope {
        id: None,
        root: root.to_owned(),
        identity: Value::Null,
        location_epoch: 0,
    };
    source.pin_identity()?;
    let _pins = source.pin_root()?;
    let mut current = Archive::capture(root, limits, true)?;
    #[cfg(windows)]
    {
        current.executable = modes.clone();
    }
    if !modes.iter().all(|key| current.files.contains_key(key))
        || current.executable != *modes
        || current.digest()? != expected
    {
        return Err(conflict());
    }
    Ok(source.identity)
}

fn rebase(source: &mut Value, old: &Path, new: &Path) -> Result<()> {
    let original = Path::new(field(source, "path")?);
    let suffix = original.strip_prefix(old).map_err(|_| conflict())?;
    for part in suffix.components() {
        let Part::Normal(name) = part else {
            return Err(conflict());
        };
        files::normal(name.to_str().ok_or_else(conflict)?)?;
    }
    source["path"] = json!(public_path(&new.join(suffix))?);
    Ok(())
}

pub(crate) fn verify_plugins_at(db: &Connection, profile: &Path) -> Result<()> {
    if db.is_autocommit()
        || db
            .prepare_cached("SELECT 1 FROM zeek_installation_publications LIMIT 1")?
            .exists([])?
        || db
            .prepare_cached(
                "SELECT 1 FROM zeek_installation_plans WHERE status='executing' LIMIT 1",
            )?
            .exists([])?
    {
        return Err(conflict());
    }
    let limits = Limits::get(db)?;
    let mut q = db.prepare_cached(
        "SELECT id,owner,snapshot_json,executable_paths FROM zeek_plugins
        WHERE deleted=0 AND blocked=0",
    )?;
    let mut rows = q.query([])?;
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let owner: String = row.get(1)?;
        let item: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        let modes = serde_json::from_str(&row.get::<_, String>(3)?)?;
        let location = path(profile, &owner, leaf(field(&item["source"], "path")?)?)?;
        let identity = verify(&location, field(&item, "package_digest")?, &modes, &limits)?;
        if item["id"] != id || !item["environment_id"].is_null() {
            return Err(conflict());
        }
        db.execute(
            "UPDATE zeek_plugins SET identity=? WHERE id=?",
            params![identity.to_string(), id],
        )?;
    }
    Ok(())
}

pub(in crate::configuration) fn relocate(db: &Connection, profile: &Path) -> Result<()> {
    let mut stmt =
        db.prepare_cached("SELECT id,owner,snapshot_json FROM zeek_plugins WHERE deleted=0")?;
    let mut rows = stmt.query([])?;
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let owner: String = row.get(1)?;
        let mut item: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        let old = PathBuf::from(field(&item["source"], "path")?);
        let root = path(profile, &owner, leaf(field(&item["source"], "path")?)?)?;
        for source in item["components"].as_array_mut().ok_or_else(conflict)? {
            rebase(source, &old, &root)?;
        }
        item["source"]["path"] = json!(public_path(&root)?);
        db.execute(
            "UPDATE zeek_plugins SET snapshot_json=? WHERE id=?",
            params![item.to_string(), id],
        )?;
        db.execute("UPDATE zeek_catalog_versions SET body=? WHERE kind='plugin' AND id=? AND superseded IS NULL",
            params![item.to_string(),id])?;
        let mut members=db.prepare_cached("SELECT c.id,c.snapshot_json FROM zeek_config_resources c
            JOIN zeek_plugin_parts p ON p.id=c.id WHERE p.plugin_id=? AND c.layer='plugin' AND c.deleted=0")?;
        let mut list = members.query([id])?;
        while let Some(entry) = list.next()? {
            let component: String = entry.get(0)?;
            let mut data: Value = serde_json::from_str(&entry.get::<_, String>(1)?)?;
            rebase(&mut data["source"], &old, &root)?;
            if data["connection"]["transport"] == "stdio"
                && let Some(cwd) = data["connection"]["cwd"].as_str()
            {
                let relative = Path::new(cwd).strip_prefix(&old).map_err(|_| forbidden())?;
                if relative.components().any(|v| !matches!(v, Part::Normal(_))) {
                    return Err(forbidden());
                }
                data["connection"]["cwd"] = json!(public_path(&root.join(relative))?);
            }
            current(db, &component, &data, false)?;
        }
    }
    Ok(())
}

fn current(db: &Connection, id: &str, item: &Value, restore: bool) -> Result<()> {
    db.execute("UPDATE zeek_config_resources SET snapshot_json=?1,blocked=CASE WHEN ?2 THEN 0 ELSE blocked END,
        enabled_override=CASE WHEN ?2 THEN 0 ELSE enabled_override END WHERE id=?3 AND layer='plugin'",
        params![item.to_string(),restore,id])?;
    db.execute("UPDATE zeek_resource_versions SET snapshot_json=?1,blocked=CASE WHEN ?2 THEN 0 ELSE blocked END
        WHERE id=?3 AND version=?4",params![item.to_string(),restore,id,item["version"].as_i64()])?;
    Ok(())
}

fn members(
    db: &Connection,
    parts: &[Value],
    owner: (&str, Option<&str>),
    snapshot: &Value,
    location: &Path,
    removed: bool,
    blocked: bool,
) -> Result<()> {
    let (plugin, scope) = owner;
    let mut components = BTreeMap::new();
    retained(db, "zeek_resource_catalog", |raw| {
        if raw["source_scope"] == "plugin" {
            components.insert(field(&raw, "id")?.to_owned(), raw.clone());
        }
        Ok(())
    })?;
    let mut seen = BTreeSet::new();
    let sources = snapshot["components"].as_array().ok_or_else(conflict)?;
    for member in parts {
        let id = field(member, "resource_id")?;
        let row = components.get(id).ok_or_else(conflict)?;
        let kind = field(row, "kind")?;
        let mut data = payload(row, "snapshot_json")?;
        let source = &data["source"];
        let approved = sources
            .iter()
            .find(|s| {
                s["qualified_name"] == source["qualified_name"]
                    && s["digest"] == source["digest"]
                    && s["scope"] == "plugin"
                    && s["path"].as_str().and_then(|v| Path::new(v).file_name())
                        == source["path"]
                            .as_str()
                            .and_then(|v| Path::new(v).file_name())
            })
            .ok_or_else(conflict)?;
        if row["workspace_id"].as_str() != scope
            || source["scope_id"] != json!(scope)
            || source["writable"] != false
            || !seen.insert(id)
            || data["id"] != id
            || !matches!(kind, "skill" | "mcp" | "workflow")
        {
            return Err(conflict());
        }
        db.execute(
            "INSERT INTO zeek_plugin_parts(id,plugin_id,kind,enabled) VALUES(?,?,?,?)",
            params![id, plugin, kind, flag(&member["enabled"])?],
        )?;
        if removed || kind == "workflow" {
            continue;
        }
        data["source"] = approved.clone();
        data["enabled"] = json!(false);
        if !blocked {
            let filename = Path::new(field(approved, "path")?);
            if !filename.starts_with(location) {
                return Err(conflict());
            }
            if kind == "skill" {
                let bytes = files::read_limited(filename, files::LIMIT)?.ok_or_else(conflict)?;
                let definition = skills::package_definition(&bytes)?;
                if files::hash(Some(&bytes)) != approved["digest"]
                    || definition != skills::normalized(data["definition"].clone())?
                {
                    return Err(conflict());
                }
            } else {
                let bytes = files::read_limited(filename, files::LIMIT)?.ok_or_else(conflict)?;
                let entries = zeekagent_mcp::parse(Some(&bytes)).map_err(mcp::failure)?;
                let declared = entries.get(field(&data, "name")?).ok_or_else(conflict)?;
                if declared.id.is_some() || declared.connection != data["connection"] {
                    return Err(conflict());
                }
            }
        }
        current(db, id, &data, !blocked)?;
    }
    if parts.len() != sources.len() {
        return Err(conflict());
    }
    Ok(())
}

pub(in crate::configuration) fn project(
    db: &Connection,
    profile: &Path,
    issues: &mut BTreeSet<String>,
) -> Result<()> {
    let mut components = BTreeMap::<String, Vec<Value>>::new();
    retained(db, "zeek_plugin_components", |row| {
        components
            .entry(field(&row, "plugin_id")?.into())
            .or_default()
            .push(row.clone());
        Ok(())
    })?;
    let mut plans = BTreeMap::new();
    retained(db, "zeek_installation_plans", |row| {
        if row["status"] == "executing" {
            issues.insert("installation_reconciliation_required".into());
        }
        if row["kind"] == "plugin" {
            plans.insert(
                field(&row, "id")?.to_owned(),
                payload(&row, "payload_json")?,
            );
        }
        Ok(())
    })?;
    let limits = Limits::get(db)?;
    retained(db, "zeek_plugin_installations", |row| {
        let id = field(&row, "id")?;
        let plan = field(&row, "plan_id")?;
        let package = plans.get(plan).ok_or_else(conflict)?;
        let scope = row["workspace_id"].as_str();
        let key = scope.unwrap_or("user");
        let name = field(&row, "name")?;
        let old = Path::new(field(&row, "root")?);
        let mut item = payload(&row, "snapshot_json")?;
        let ns = format!("plugin:{key}:{name}");
        if row["scope_key"] != key
            || id
                != format!(
                    "plugin_{}",
                    &digest(&json!({"plan_id":plan,"name":name}))?[7..39]
                )
            || item["id"] != id
            || item["name"] != name
            || item["version"] != row["version"]
            || item["source"]["scope_id"] != json!(scope)
            || item["source"]["path"] != row["root"]
            || item["source"]["qualified_name"] != ns
            || item["package_digest"] != package["package"]["digest"]
            || item["source"]["digest"] != item["package_digest"]
            || item["environment_id"] != row["environment_id"]
            || package["target_name"] != name
            || package["target_root"] != row["root"]
        {
            return Err(conflict());
        }
        validation::check("Plugin", &item)?;
        let suffix = leaf(field(&row, "root")?)?;
        files::normal(name)?;
        if !suffix.starts_with(&format!("{name}-")) {
            return Err(conflict());
        }
        let location = path(profile, key, suffix)?;
        let modes: BTreeSet<String> = serde_json::from_value(
            package["package"]
                .get("executable_paths")
                .cloned()
                .unwrap_or_else(|| json!([])),
        )?;
        let deleted = flag(&row["deleted"])?;
        let mut blocked = !item["environment_id"].is_null();
        let identity = if deleted {
            Value::Null
        } else {
            match verify(&location, field(&item, "package_digest")?, &modes, &limits) {
                Ok(actual) => actual,
                Err(_) => {
                    blocked = true;
                    Value::Null
                }
            }
        };
        item["source"]["path"] = json!(public_path(&location)?);
        item["source"]["scope"] = json!("plugin");
        item["enabled"] = json!(false);
        item["status"] = json!(if blocked { "unavailable" } else { "disabled" });
        if blocked && !deleted {
            issues.insert("plugin_history_requires_review".into());
        }
        for source in item["components"].as_array_mut().ok_or_else(conflict)? {
            rebase(source, old, &location)?;
        }
        db.execute("INSERT INTO zeek_plugins(id,owner,name,plan_id,version,deleted,blocked,snapshot_json,identity,executable_paths)
            VALUES(?,?,?,?,?,?,?,?,?,?)",params![id,scope.unwrap_or(""),name,plan,row["version"].as_i64(),deleted,blocked,
                item.to_string(),identity.to_string(),serde_json::to_string(&modes)?])?;
        let parts = components.remove(id).unwrap_or_default();
        members(db, &parts, (id, scope), &item, &location, deleted, blocked)?;
        Ok(())
    })?;
    if !components.is_empty() {
        return Err(conflict());
    }
    Ok(())
}
