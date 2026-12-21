//! Only workspace-local declarations cross a portable archive. Compiled
//! versions, grants, execution bindings and approval authority stay local.
use super::*;
use crate::execution::JobLease;
use std::collections::{BTreeMap, BTreeSet};

pub(crate) fn export_workspace(db: &Connection, workspace: &str, bundle: &mut Value) -> Result<()> {
    conversations::current(db, "workspace", workspace)?;
    configuration::unlocked(db, workspace)?;
    let mut stmt = db.prepare_cached(
        "SELECT id,document_json,snapshot_json FROM zeek_workflows
          WHERE owner=? AND deleted=0 AND plugin_id IS NULL ORDER BY document_id,id",
    )?;
    let mut rows = stmt.query([workspace])?;
    let mut items = vec![];
    let mut bytes = 0usize;
    while let Some(row) = rows.next()? {
        let id: String = row.get(0)?;
        let raw: String = row.get(1)?;
        bytes = bytes
            .checked_add(raw.len())
            .filter(|n| *n <= 64 * 1024 * 1024)
            .ok_or_else(invalid)?;
        let doc: Value = serde_json::from_str(&raw)?;
        let identity: Value = serde_json::from_str(&row.get::<_, String>(2)?)?;
        if identity["id"] != id
            || identity["source"]["scope_id"] != workspace
            || identity["source"]["scope"] != "workspace_zeek"
            || source_id(field(&doc, "id")?, Some(workspace)) != id
        {
            return Err(conflict());
        }
        items.push(
            json!({"source_id":id,"qualified_name":field(&identity["source"],"qualified_name")?,
            "document":doc}),
        );
    }
    bundle["workflows"] = json!(items);
    Ok(())
}

fn token(transfer: &str, id: &str) -> String {
    let hash = digest(&json!({"import_job":transfer,"source_id":id}));
    hash[7..39].to_owned()
}

pub(crate) fn preview_import(
    db: &Connection,
    workspace: &str,
    bundle: &Value,
    transfer_id: &str,
    policy: &str,
) -> Result<Value> {
    conversations::current(db, "workspace", workspace)?;
    configuration::unlocked(db, workspace)?;
    if !matches!(policy, "rename" | "reject") || transfer_id.is_empty() {
        return Err(invalid());
    }
    let mut names=db.prepare_cached(
        "SELECT document_id FROM zeek_workflows WHERE owner=? AND deleted=0 AND plugin_id IS NULL"
    )?.query_map([workspace],|r|r.get::<_,String>(0))?.collect::<rusqlite::Result<BTreeSet<_>>>()?;
    let mut result = json!({});
    let incoming = bundle["workflows"]
        .as_array()
        .filter(|v| v.len() <= 256)
        .ok_or_else(invalid)?;
    for item in incoming {
        ensure_fields(item, &["source_id", "qualified_name", "document"])?;
        field(item, "qualified_name")?;
        let id = field(item, "source_id")?;
        if result.get(id).is_some() {
            return Err(conflict());
        }
        let graph = compile(&item["document"])?;
        let mut name = field(graph.document(), "id")?.to_owned();
        if names.contains(&name) && policy == "rename" {
            let head = name.chars().take(42).collect::<String>();
            name = format!(
                "{}-import-{}",
                head.trim_end_matches('-'),
                &token(transfer_id, id)[24..]
            );
        }
        if !names.insert(name.clone()) {
            return Err(conflict().details(json!({"category":"workflows","name":name})));
        }
        result[id] = json!(name);
    }
    if names.len() > 256 {
        return Err(conflict());
    }
    Ok(result)
}

fn aliases(bundle: &Value, kind: &str, mapping: &Value) -> Result<BTreeMap<String, String>> {
    let mut references = BTreeMap::new();
    let Some(items) = bundle[kind].as_array() else {
        return Ok(references);
    };
    let name = |v: &Value| {
        if kind == "workflows" {
            v["document"]["id"].clone()
        } else {
            v["definition"]["name"].clone()
        }
    };
    for item in items {
        let Some(target) = mapping[field(item, "source_id")?].as_str() else {
            continue;
        };
        let short = name(item);
        let mut keys = vec![field(item, "source_id")?, field(item, "qualified_name")?];
        if items.iter().filter(|other| name(other) == short).count() == 1 {
            keys.push(short.as_str().ok_or_else(invalid)?)
        }
        for key in keys {
            if references
                .insert(key.to_owned(), target.to_owned())
                .is_some_and(|old| old != target)
            {
                return Err(conflict());
            }
        }
    }
    Ok(references)
}

fn remap(archive: &Value, payload: &Value) -> Result<Vec<(String, Value)>> {
    let owner = field(payload, "workspace_id")?;
    let names = &payload["names"];
    let agents = aliases(archive, "agents", names)?;
    let workflows = aliases(archive, "workflows", names)?;
    let mut items = vec![];
    for item in archive["workflows"].as_array().ok_or_else(invalid)? {
        let id = field(item, "source_id")?;
        let mut doc = item["document"].clone();
        doc["id"] = json!(field(names, id)?);
        for node in doc["nodes"]
            .as_object_mut()
            .ok_or_else(invalid)?
            .values_mut()
        {
            match node["type"].as_str() {
                Some("agent") => {
                    node["model_ref"] = Value::Null;
                    if let Some(replacement) = agents.get(field(node, "agent_ref")?) {
                        node["agent_ref"] = json!(replacement)
                    }
                }
                Some("subgraph") => {
                    if let Some(target) = workflows.get(field(node, "workflow_ref")?) {
                        node["workflow_ref"] = json!(format!("workspace:{owner}:{target}"));
                    }
                }
                _ => (),
            }
        }
        let checked = compile(&doc)?;
        let (name, description) = catalog::metadata(checked.document())?;
        items.push((
            id.to_owned(),
            json!({"write_scope":{"scope":"workspace","workspace_id":owner},
            "document":checked.document(),"name":name,"description":description,"enabled":false}),
        ));
    }
    Ok(items)
}

pub(crate) async fn import_workspace(
    store: &Store,
    lease: &JobLease,
    bundle: &Value,
) -> Result<usize> {
    let owner = lease.workspace_id.as_deref().ok_or_else(forbidden)?;
    if lease.kind != "workspace_import"
        || lease.payload["workspace_id"] != owner
        || !lease.payload["selection"]
            .as_array()
            .is_some_and(|v| v.iter().any(|k| k == "workflows"))
    {
        return Err(forbidden());
    }
    let items = remap(bundle, &lease.payload)?;
    let transfer = field(&lease.payload, "transfer_id")?;
    let count = items.len();
    for (id, body) in items {
        let guard = lease.clone();
        store
            .read(move |db| {
                let mut req = Call::new("verifyWorkflowImport");
                req.epoch = guard.epoch.clone();
                execution::validate_job_lease(db, &req, &guard)?;
                let identity = field(&guard.payload, "workspace_id")?;
                let (root,bound,epoch):(String,String,i64)=db.prepare_cached(
               "SELECT canonical_root,root_identity,location_epoch FROM zeek_workspaces WHERE id=?
                   AND archived_at IS NULL AND deleted_at IS NULL")?
              .query_row([identity],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?)))?;
                if guard.payload["root"] != root
                    || guard.payload["root_identity"] != serde_json::from_str::<Value>(&bound)?
                    || guard.payload["location_epoch"] != epoch
                {
                    return Err(forbidden());
                }
                Ok(())
            })
            .await?;
        let mut req = Call::new("createWorkflow");
        req.epoch = lease.epoch.clone();
        req.body = body;
        let marker = format!("import_workflow_{}", token(transfer, &id));
        let key = RequestKey::new("POST", "/api/v1/workflows", &marker, &req)?;
        let response = dispatch(store, req, Some(key)).await?;
        if response.body["enabled"] != false || response.body["source"]["scope_id"] != owner {
            return Err(conflict());
        }
    }
    Ok(count)
}
