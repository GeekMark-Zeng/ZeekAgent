//! Installed templates never write to the user's workflows folder. Plugin
//! visibility and the explicit per-workflow switch are separate authorities.
use super::*;

pub(crate) fn validate_plugin_template(doc: &Value) -> Result<Value> {
    let graph = compile(doc)?;
    let (name, _) = catalog::metadata(graph.document())?;
    Ok(json!({"name":name,"document":graph.document()}))
}

fn changed(db: &Connection, req: &Call, row: &Value) -> Result<()> {
    crate::emit(
        db,
        req,
        "configuration.changed",
        json!({"resource_kind":"workflow","resource_id":row["id"],
        "version":row["version"],"config_digest":digest(row)}),
        json!({}),
    )?;
    Ok(())
}

pub(crate) fn publish_plugin_template(
    db: &Connection,
    req: &Call,
    owner: Option<&str>,
    plugin_id: &str,
    source: &Value,
    definition: &Value,
    enabled: bool,
) -> Result<Value> {
    let id = field(source, "component_id")?;
    if db.is_autocommit()
        || plugin_id.is_empty()
        || source["scope"] != "plugin"
        || source["scope_id"] != json!(owner)
        || source["writable"] != false
        || !field(source, "qualified_name")?
            .starts_with(&format!("plugin:{}:", owner.unwrap_or("user")))
        || !Path::new(field(source, "path")?).is_absolute()
    {
        return Err(forbidden());
    }
    let hash = field(source, "digest")?;
    if hash
        .strip_prefix("sha256:")
        .is_none_or(|value| value.len() != 64 || !value.bytes().all(|b| b.is_ascii_hexdigit()))
    {
        return Err(invalid());
    }
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_workflows WHERE owner=? AND deleted=0
          AND json_extract(snapshot_json,'$.source.qualified_name')=?",
        )?
        .exists([owner.unwrap_or_default(), field(source, "qualified_name")?])?
    {
        return Err(conflict());
    }
    let mut provenance = source.clone();
    provenance
        .as_object_mut()
        .ok_or_else(invalid)?
        .remove("component_id");
    let template = &definition["document"];
    let checked = validate_plugin_template(template)?;
    if checked != *definition {
        return Err(conflict());
    }
    let (name, desc) = catalog::metadata(template)?;
    let kinds = template["nodes"]
        .as_object()
        .ok_or_else(invalid)?
        .values()
        .map(|v| field(v, "type"))
        .collect::<Result<BTreeSet<_>>>()?;
    let row = json!({"id":id,"version":1,"created_at":req.now,"updated_at":req.now,
        "name":name,"description":desc,"source":provenance,"node_types":kinds,
        "enabled":false,"template_document":template,"current_version_id":null});
    db.execute(
        "INSERT INTO zeek_workflows(id,owner,path,document_id,document_json,source_digest,
        revision,plugin_id,plugin_active,enabled_override,snapshot_json)
        VALUES(?,?,?,?,?,?,1,?,?,0,?)",
        params![
            id,
            owner.unwrap_or_default(),
            format!("plugin/{id}"),
            format!("plugin:{id}:{}", field(template, "id")?),
            template.to_string(),
            hash,
            plugin_id,
            enabled,
            row.to_string()
        ],
    )?;
    changed(db, req, &row)?;
    Ok(row)
}

struct Template {
    id: String,
    owner: String,
    active: bool,
    selected: bool,
    row: Value,
}

impl Template {
    fn load(db: &Connection, id: &str) -> Result<Self> {
        let (owner,enabled,selected,raw,version):(String,bool,bool,String,u64)=db.prepare_cached(
            "SELECT owner,plugin_active,enabled_override,snapshot_json,revision FROM zeek_workflows
             WHERE id=? AND plugin_id IS NOT NULL AND deleted=0"
        )?.query_row([id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?)))
          .optional()?.ok_or_else(Error::missing)?;
        let row: Value = serde_json::from_str(&raw)?;
        if row["id"] != id || row["version"] != version || row["source"]["scope"] != "plugin" {
            return Err(conflict());
        }
        Ok(Self {
            id: id.into(),
            owner,
            active: enabled,
            selected,
            row,
        })
    }
    fn store(mut self, db: &Connection, req: &Call, retire: bool) -> Result<Value> {
        let version = self.row["version"].as_i64().ok_or_else(conflict)?;
        let enabled =
            !retire && self.active && self.selected && self.row["current_version_id"].is_string();
        if !enabled && self.row["enabled"] == true && db.prepare_cached(
                "SELECT 1 FROM zeek_workflow_runs wr JOIN zeek_workflow_versions v ON v.id=wr.version_id
                  JOIN zeek_runs r ON r.id=wr.run_id WHERE v.workflow_id=?
                  AND r.status NOT IN('succeeded','failed','cancelled')")?.exists([&self.id])?{
                return Err(conflict())
        }
        if retire {
            require_unused(db, "workflow", &self.id)?;
        }
        self.row["version"] = json!(version.checked_add(1).ok_or_else(conflict)?);
        self.row["enabled"] = json!(enabled);
        self.row["updated_at"] = json!(req.now);
        if db.execute("UPDATE zeek_workflows SET revision=revision+1,enabled_override=?,plugin_active=?,
           deleted=?,snapshot_json=? WHERE id=? AND revision=? AND deleted=0 AND plugin_id IS NOT NULL",
            params![self.selected,self.active,retire,self.row.to_string(),self.id,version])?!=1{return Err(stale())}
        changed(db, req, &self.row)?;
        Ok(self.row)
    }
}

fn adjust(
    db: &Connection,
    req: &Call,
    owner: Option<&str>,
    plugin_id: &str,
    state: Option<bool>,
) -> Result<()> {
    if db.is_autocommit() {
        return Err(forbidden());
    }
    let ids = db
        .prepare_cached(
            "SELECT id FROM zeek_workflows WHERE owner=? AND plugin_id=? AND deleted=0",
        )?
        .query_map([owner.unwrap_or_default(), plugin_id], |r| {
            r.get::<_, String>(0)
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for id in ids {
        let mut template = Template::load(db, &id)?;
        if state == Some(template.active) {
            continue;
        }
        template.active = state.unwrap_or(false);
        template.store(db, req, state.is_none())?;
    }
    Ok(())
}

pub(crate) fn set_plugin_enabled(
    db: &Connection,
    req: &Call,
    owner: Option<&str>,
    plugin_id: &str,
    enabled: bool,
) -> Result<()> {
    adjust(db, req, owner, plugin_id, Some(enabled))
}
pub(crate) fn retire_plugin(
    db: &Connection,
    req: &Call,
    owner: Option<&str>,
    plugin_id: &str,
) -> Result<()> {
    adjust(db, req, owner, plugin_id, None)
}

fn edit(db: &Connection, req: &Call) -> Result<Reply> {
    let id = parameter(req, "workflow_id")?;
    let mut template = Template::load(db, id)?;
    configuration::unlocked(db, &template.owner)?;
    if req.version.is_none() {
        return Err(Error::new(
            428,
            "precondition_required",
            "Supply a workflow revision.",
        ));
    }
    if req.version != template.row["version"].as_i64() {
        return Err(stale());
    }
    let owner = (!template.owner.is_empty()).then_some(template.owner.as_str());
    if let Some(workspace) = owner {
        conversations::current(db, "workspace", workspace)?;
    }
    match req.operation.as_str() {
        "patchWorkflow" => {
            ensure_fields(&req.body, &["enabled"])?;
            let level = req.body["enabled"].as_bool().ok_or_else(invalid)?;
            if level && (!template.active || template.row["current_version_id"].is_null()) {
                return Err(conflict());
            }
            template.selected = level;
            versioned(template.store(db, req, false)?)
        }
        "createWorkflowVersion" => {
            ensure_fields(&req.body, &["source"])?;
            let graph = compile(&decode(&req.body["source"])?)?;
            if *graph.document() != template.row["template_document"] {
                return Err(forbidden());
            }
            let (v, deps) = catalog::issue_version(db, req, owner, id, &graph)?;
            catalog::save_version(db, id, &v, &deps)?;
            template.row["current_version_id"] = v["id"].clone();
            template.store(db, req, false)?;
            let url = format!("/api/v1/workflows/{id}/versions/{}", field(&v, "id")?);
            let n = v["version"].as_i64().ok_or_else(conflict)?;
            Ok(Reply::json(201, v).version(n).location(url))
        }
        _ => Err(forbidden()),
    }
}

pub(super) async fn change(store: &Store, req: Call, key: Option<RequestKey>) -> Result<Reply> {
    match key {
        Some(key) => store.mutate(req, key, |_, _| Ok(()), edit).await,
        None if req.operation == "patchWorkflow" => store.write(move |db| edit(db, &req)).await,
        None => Err(forbidden()),
    }
}
