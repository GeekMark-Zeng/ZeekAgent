//! Preserve the public identity of archived workflow versions. A retained
//! definition must pass native compilation and dependency checks before use.
use super::*;
use crate::history::retained;

fn payload(row: &Value, key: &str) -> Result<Value> {
    zeekagent_domain::strict_json(field(row, key)?).map_err(|_| conflict())
}

fn flag(row: &Value, name: &str) -> bool {
    row[name] == true || row[name] == 1
}

fn relative(owner: &str, path: &str) -> Result<()> {
    let prefix = if owner.is_empty() {
        "workflows/"
    } else {
        ".zeek/workflows/"
    };
    let tail = path.strip_prefix(prefix).ok_or_else(conflict)?;
    if tail.contains('/')
        || !matches!(tail.rsplit('.').next(), Some("yaml" | "yml"))
        || zeekagent_delegation::leaf(tail).is_err()
    {
        return Err(conflict());
    }
    Ok(())
}

pub(crate) fn relocate_profile(db: &Connection, profile: &Path) -> Result<()> {
    if db.is_autocommit() || !profile.is_absolute() {
        return Err(conflict());
    }
    let items = db
        .prepare_cached("SELECT id,path FROM zeek_workflows WHERE owner='' AND plugin_id IS NULL")?
        .query_map([], |r| Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?)))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for (id, path) in items {
        relative("", &path)?;
        let current = profile.join(path);
        db.execute(
            "UPDATE zeek_workflows SET snapshot_json=json_set(snapshot_json,'$.source.path',?) WHERE id=?",
            params![current.to_str().ok_or_else(conflict)?,id])?;
    }
    // Configuration relocates the owning installer first. An old absolute
    // component path can never supersede that verified package location.
    let parts = db
        .prepare_cached(
            "SELECT w.id,w.path,json_extract(p.snapshot_json,'$.source.path')
          FROM zeek_workflows w JOIN zeek_plugins p ON w.plugin_id=p.id AND p.owner=w.owner
           JOIN zeek_plugin_parts c ON c.plugin_id=p.id AND c.id=w.id AND c.kind='workflow'
          WHERE w.plugin_id IS NOT NULL AND w.path LIKE 'plugin/%/%'",
        )?
        .query_map([], |r| {
            Ok((
                r.get::<_, String>(0)?,
                r.get::<_, String>(1)?,
                r.get::<_, String>(2)?,
            ))
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for (id, key, root) in parts {
        let relative = key
            .strip_prefix(&format!("plugin/{id}/"))
            .ok_or_else(conflict)?;
        let target = component_path(&root, relative)?;
        db.execute(
            "UPDATE zeek_workflows SET snapshot_json=json_set(snapshot_json,'$.source.path',?)
              WHERE id=? AND plugin_id IS NOT NULL",
            params![target, id],
        )?;
    }
    Ok(())
}

fn component_path(root: &str, path: &str) -> Result<String> {
    if !Path::new(root).is_absolute() || zeekagent_delegation::leaf(path).is_err() {
        return Err(conflict());
    }
    Ok(Path::new(root)
        .join(path)
        .to_str()
        .ok_or_else(conflict)?
        .into())
}

fn retained_plugin(db: &Connection, row: &Value, mut item: Value, definition: Value) -> Result<()> {
    let id = field(row, "id")?;
    let key = field(row, "source_key")?;
    let workspace = row["workspace_id"].as_str().unwrap_or_default();
    let (plugin, raw, deleted): (String, String, bool) = db
        .prepare_cached(
            "SELECT p.id,p.snapshot_json,p.deleted FROM zeek_plugins p
           JOIN zeek_plugin_parts c ON c.plugin_id=p.id AND c.kind='workflow'
          WHERE c.id=? AND p.owner=?",
        )?
        .query_row(params![id, workspace], |r| {
            Ok((r.get(0)?, r.get(1)?, r.get(2)?))
        })
        .optional()?
        .ok_or_else(conflict)?;
    let owner: Value = serde_json::from_str(&raw)?;
    let source = &owner["source"];
    let resource = &item["source"];
    let token = digest(&json!({"plugin":plugin,"kind":"workflow","name":key}));
    let name = format!("{}/{}", field(source, "qualified_name")?, key);
    if id != format!("workflow_{}", &token[7..39])
        || item["id"] != id
        || item["version"] != row["version"]
        || resource["scope"] != "plugin"
        || resource["scope_id"] != row["workspace_id"]
        || resource["writable"] != false
        || resource["qualified_name"] != name
        || resource["digest"] != row["source_digest"]
        || digest(&definition) != row["source_digest"]
        || flag(row, "deleted") != deleted
        || !item["template_document"].is_object()
        || definition != item["template_document"]
    {
        return Err(conflict());
    }
    let relative = field(row, "relative_path")?;
    item["source"]["path"] = json!(component_path(field(source, "path")?, relative)?);
    item["enabled"] = json!(false);
    db.execute(
        "INSERT INTO zeek_workflows(id,owner,path,document_id,document_json,source_digest,revision,
            plugin_id,plugin_active,enabled_override,deleted,snapshot_json)
         VALUES(?,?,?,?,?,?,?,?,0,0,?,?)",
        params![
            id,
            workspace,
            format!("plugin/{id}/{relative}"),
            format!("plugin:{id}:{}", field(&definition, "id")?),
            definition.to_string(),
            field(row, "source_digest")?,
            row["version"].as_i64(),
            plugin,
            deleted,
            item.to_string()
        ],
    )?;
    Ok(())
}

fn catalog_entry(db: &Connection, profile: &Path, row: &Value) -> Result<()> {
    let mut resource = payload(row, "snapshot_json")?;
    let document = payload(row, "entry_json")?;
    if row["source_scope"] == "plugin" {
        return retained_plugin(db, row, resource, document);
    }
    let id = field(row, "id")?;
    let doc = field(row, "source_key")?;
    let owner = row["workspace_id"].as_str();
    let workspace = owner.unwrap_or_default();
    let path = field(row, "relative_path")?;
    relative(workspace, path)?;
    if document["id"] != doc
        || source_id(doc, owner) != id
        || resource["id"] != id
        || resource["version"] != row["version"]
        || resource["source"]["scope_id"] != row["workspace_id"]
        || resource["source"]["scope"]
            != if owner.is_some() {
                "workspace_zeek"
            } else {
                "user_zeek"
            }
        || resource["source"]["digest"] != row["source_digest"]
    {
        return Err(conflict());
    }
    let scope = Scope::load(db, profile, owner, false)?;
    resource["source"]["path"] = json!(scope.root.join(path));
    db.execute(
        "INSERT INTO zeek_workflows(id,owner,path,document_id,document_json,source_digest,revision,
            enabled_override,deleted,snapshot_json) VALUES(?,?,?,?,?,?,?,?,?,?)",
        params![
            id,
            workspace,
            path,
            doc,
            document.to_string(),
            field(row, "source_digest")?,
            row["version"].as_i64(),
            flag(row, "enabled_override"),
            flag(row, "deleted"),
            resource.to_string()
        ],
    )?;
    Ok(())
}

fn compatible(native: &Value, legacy: &Value) -> bool {
    let Some(items) = native["bindings"].as_object() else {
        return false;
    };
    for (name, item) in items {
        match item["node_type"].as_str() {
            Some("agent") => {
                let prior = &legacy["agents"][name];
                let source = &legacy["models"][name];
                if prior["sources"] != item["agent"]["sources"]
                    || digest(&prior["definition"]) != item["agent"]["definition_digest"]
                    || source["provider_resource_id"] != item["model_source_id"]
                    || source["model_ref"] != item["model_ref"]
                    || source["provider"]["version"] != item["model_revision"]
                    || legacy["fallbacks"][name]
                        .as_array()
                        .is_some_and(|v| !v.is_empty())
                    || legacy["agent_mcp"][name]
                        .as_array()
                        .is_some_and(|v| !v.is_empty())
                    || legacy["skills"][name]
                        .as_array()
                        .is_some_and(|v| !v.is_empty())
                {
                    return false;
                }
            }
            Some("subgraph") => {
                let child = &legacy["subgraphs"][name];
                if child["id"] != item["version_id"]
                    || child["compiled_graph_digest"] != item["graph_digest"]
                {
                    return false;
                }
            }
            // A prior connection cannot be used as a newly approved MCP server.
            _ => return false,
        }
    }
    true
}

pub(crate) fn import_history(db: &Connection, profile: &Path) -> Result<Vec<String>> {
    if db.is_autocommit() {
        return Err(conflict());
    }
    let mut issues = BTreeSet::new();
    retained(db, "zeek_resource_catalog", |row| {
        if row["kind"] == "workflow" {
            catalog_entry(db, profile, &row)?;
        }
        Ok(())
    })?;
    retained(db, "zeek_resource_versions", |row| {
        let id = field(&row, "resource_id")?;
        let current: Option<i64> = db
            .prepare_cached("SELECT revision FROM zeek_workflows WHERE id=?")?
            .query_row([id], |r| r.get(0))
            .optional()?;
        if let Some(latest) = current {
            let value = payload(&row, "snapshot_json")?;
            if value["id"] != id
                || value["version"] != row["version"]
                || row["version"].as_i64().is_none_or(|n| n > latest)
            {
                return Err(conflict());
            }
        }
        Ok(())
    })?;
    retained(db, "zeek_workflow_versions", |row| {
        let v = payload(&row, "snapshot_json")?;
        let deps = payload(&row, "dependencies_json")?;
        if v["id"] != row["id"]
            || v["version"] != row["version"]
            || v["workflow_id"] != row["workflow_id"]
            || v["compiled_graph_digest"] != row["compiled_graph_digest"]
            || v["document_digest"] != row["document_digest"]
            || v["resource_digests"] != deps["digests"]
            || digest(&v["document"]) != v["document_digest"]
        {
            return Err(conflict());
        }
        db.execute("INSERT INTO zeek_workflow_versions(id,workflow_id,version,document_digest,graph_digest,
            snapshot_json,dependency_json) VALUES(?,?,?,?,?,?,'{}')",params![field(&row,"id")?,
            field(&row,"workflow_id")?,v["version"].as_i64(),field(&v,"document_digest")?,
            field(&v,"compiled_graph_digest")?,v.to_string()])?;
        Ok(())
    })?;
    retained(db, "zeek_workflow_dependencies", |row| {
        db.execute(
            "INSERT INTO zeek_workflow_uses(version_id,kind,resource_id) VALUES(?,?,?)",
            params![
                field(&row, "version_id")?,
                field(&row, "resource_kind")?,
                field(&row, "resource_id")?
            ],
        )?;
        Ok(())
    })?;
    retained(db, "zeek_workflow_versions", |row| {
        let version = payload(&row, "snapshot_json")?;
        let prior = payload(&row, "dependencies_json")?;
        let id = field(&version, "workflow_id")?;
        let owner: String = db
            .prepare_cached("SELECT owner FROM zeek_workflows WHERE id=?")?
            .query_row([id], |r| r.get(0))?;
        let result = compile(&version["document"]).and_then(|graph| {
            let deps = dependencies::freeze(
                db,
                &graph,
                (!owner.is_empty()).then_some(owner.as_str()),
                id,
            )?;
            if !compatible(&deps, &prior) {
                return Err(conflict());
            }
            Ok((graph.fingerprint(&deps["digests"]), deps))
        });
        match result {
            Ok((native, deps)) => {
                db.execute("UPDATE zeek_workflow_versions SET native_digest=?,dependency_json=? WHERE id=?",
                    params![native,deps.to_string(),field(&version,"id")?])?;
            }
            Err(_) => {
                issues.insert("workflow_version_requires_review".to_owned());
            }
        }
        Ok(())
    })?;
    retained(db, "zeek_workflow_debug", |row| {
        let options = payload(&row, "snapshot_json")?;
        let id = field(&row, "run_id")?;
        let (status,generation,version):(String,i64,String)=db.prepare_cached(
           "SELECT status,generation,json_extract(snapshot_json,'$.workflow_version_id') FROM zeek_runs WHERE id=?"
        )?.query_row([id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?)))?;
        if !matches!(status.as_str(), "failed" | "succeeded" | "cancelled") {
            issues.insert("workflow_resume_requires_review".to_owned());
        }
        if !options["breakpoints"].is_array() {
            return Err(conflict());
        }
        db.execute(
            "INSERT INTO zeek_workflow_runs(run_id,version_id,generation,revision,control_json,
         breakpoint_version,breakpoints_json) VALUES(?,?,?,1,'{\"legacy\":true}',?,?)",
            params![
                id,
                version,
                generation,
                options["version"].as_i64(),
                options["breakpoints"].to_string()
            ],
        )?;
        Ok(())
    })?;
    retained(db, "zeek_workflow_edits", |row| {
        if !matches!(
            field(&row, "status")?,
            "completed" | "committed" | "failed" | "cancelled"
        ) {
            issues.insert("workflow_edit_requires_review".to_string());
        }
        Ok(())
    })?;
    Ok(issues.into_iter().collect())
}
