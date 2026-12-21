//! Capture all public rows at a single read snapshot. No filesystem access
//! or archive compression is performed while holding the shared writer.
use super::*;

pub(super) fn sessions(db: &Connection, ws: &str) -> Result<Vec<(String, i64)>> {
    Ok(db
        .prepare_cached(
            "SELECT id,version FROM zeek_sessions
        WHERE workspace_id=? AND deleted_at IS NULL ORDER BY created_at,id",
        )?
        .query_map([ws], |r| Ok((r.get(0)?, r.get(1)?)))?
        .collect::<rusqlite::Result<_>>()?)
}

fn history_rows(db: &Connection, sql: &str, session: &str, remaining: &mut u64) -> Result<Value> {
    let mut statement = db.prepare_cached(sql)?;
    let mut rows = statement.query([session])?;
    let mut values = vec![];
    while let Some(row) = rows.next()? {
        let raw = row.get_ref(0)?.as_str().map_err(|_| Error::unavailable())?;
        *remaining = remaining.checked_sub(raw.len() as u64).ok_or_else(large)?;
        values.push(serde_json::from_str(raw)?);
    }
    Ok(Value::Array(values))
}

fn records(
    db: &Connection,
    req: &Call,
    versions: &[(String, i64)],
    bundle: &mut Value,
    mut left: u64,
) -> Result<()> {
    let mut captured = vec![];
    let mut assets = BTreeMap::new();
    let owners = versions
        .iter()
        .map(|v| v.0.as_str())
        .collect::<BTreeSet<_>>();
    for (id, _) in versions {
        let mut call = Call::new("exportSession");
        call.now = req.now.clone();
        call.epoch = req.epoch.clone();
        call.path.insert("session_id".into(), id.clone());
        call.body = json!({"format":"json","include_subagent_details":true,"include_images":true,"include_artifacts":true});
        let mut source = exports::prepare(db, &call)?;
        let mut data = source["document"].take();
        data.as_object_mut()
            .ok_or_else(invalid)?
            .remove("subagent_summaries");
        let parent = data["session"]["parent_session_id"].as_str();
        if parent.is_some_and(|owner| !owners.contains(owner)) {
            data["session"]["parent_session_id"] = Value::Null;
        }
        left = left
            .checked_sub(serde_json::to_vec(&data)?.len() as u64)
            .ok_or_else(large)?;
        data["turns"] = history_rows(
            db,
            "SELECT body FROM zeek_catalog_versions
            WHERE kind='turn' AND owner=? AND superseded IS NULL ORDER BY position",
            id,
            &mut left,
        )?;
        data["runs"] = history_rows(
            db,
            "SELECT snapshot_json FROM zeek_runs
            WHERE session_id=? ORDER BY created_at,id",
            id,
            &mut left,
        )?;
        data["links"] = history_rows(
            db,
            "SELECT json_object('message_id',message_id,'context_epoch',context_epoch)
            FROM zeek_session_messages WHERE session_id=? ORDER BY ordinal",
            id,
            &mut left,
        )?;
        // A retired parent can leave an immutable snapshot pinned by a
        // descendant. Export the visible message, never revive deleted rows.
        let messages = data["messages"].as_array_mut().ok_or_else(invalid)?;
        let mut adopted = vec![];
        for (position, item) in messages.iter_mut().enumerate() {
            if !owners.contains(field(item, "session_id")?) {
                let shared = digest(&json!({"owner":id,"message":item["id"]}))?;
                item["id"] = json!(format!("msg_{}", &shared[7..39]));
                item["session_id"] = json!(id);
                for key in ["turn_id", "invocation_id", "attempt_id"] {
                    item[key] = Value::Null;
                }
                adopted.push((position, item["id"].clone()));
            }
        }
        for (position, msg) in adopted {
            let link = data["links"].get_mut(position).ok_or_else(invalid)?;
            link["message_id"] = msg;
        }
        for item in list(&source, "artifacts")? {
            let key = field(item, "id")?.to_owned();
            if let Some(prev) = assets.insert(key, item.clone())
                && &prev != item
            {
                return Err(changed());
            }
        }
        captured.push(data);
    }
    bundle["sessions"] = Value::Array(captured);
    bundle["artifacts"] = Value::Array(assets.into_values().collect());
    Ok(())
}

pub(super) fn export(db: &Connection, root: &Path, req: &Call, mut payload: Value) -> Result<Plan> {
    let max = max_size(db)?;
    let ws = parameter(req, "workspace_id")?;
    let mut bundle = json!({"format":"zeek.workspace/1","selection":req.body["selection"],"captured_at":req.now,
        "workspace":current(db,"workspace",ws)?,"configuration":null,"sessions":[],"memories":[],
        "agents":[],"skills":[],"workflows":[],"artifacts":[],"diagnostics":[]});
    let mut files = Files::new();
    let mut executable = Modes::new();
    if LOCAL.iter().any(|name| selected(&bundle, name)) {
        configuration::export_workspace(db, ws, &mut bundle, &mut files, &mut executable)?;
    }
    if selected(&bundle, "workflows") {
        workflows::export_workspace(db, ws, &mut bundle)?;
    }
    let mut left = files.values().try_fold(max, |n, bytes| {
        n.checked_sub(bytes.len() as u64).ok_or_else(large)
    })?;
    let mut versions = vec![];
    if selected(&bundle, "sessions") {
        versions = sessions(db, ws)?;
        records(db, req, &versions, &mut bundle, left)?;
    }
    let manifest = serde_json::to_vec(&bundle)?;
    left = left.checked_sub(manifest.len() as u64).ok_or_else(large)?;
    for item in list(&bundle, "artifacts")? {
        let digest = field(item, "digest")?;
        let name = format!(
            "artifacts/{}",
            digest.strip_prefix("sha256:").ok_or_else(invalid)?
        );
        if let std::collections::btree_map::Entry::Vacant(entry) = files.entry(name) {
            let size = item["byte_length"].as_u64().ok_or_else(invalid)?;
            left = left.checked_sub(size).ok_or_else(large)?;
            entry.insert(artifacts::load_blob(root, digest, size, max)?);
        }
    }
    if files.insert("workspace.json".into(), manifest).is_some() {
        return Err(invalid());
    }
    manifest::verify(&bundle, &files, &executable)?;
    payload["selection"] = req.body["selection"].clone();
    Ok(Plan {
        payload,
        versions,
        max,
        files,
        executable,
    })
}

pub(super) fn check_selection(owner: &Value, bundle: &Value) -> Result<()> {
    let requested = list(owner, "selection")?;
    let mut names = BTreeSet::new();
    if requested.is_empty()
        || requested.iter().any(|name| {
            name.as_str()
                .is_none_or(|key| !names.insert(key) || !selected(bundle, key))
        })
    {
        return Err(invalid());
    }
    Ok(())
}

fn extend(output: &mut Value, addition: Value) -> Result<()> {
    for (id, name) in addition.as_object().ok_or_else(invalid)? {
        if output.get(id).is_some() || !name.is_string() {
            return Err(invalid());
        }
        output[id] = name.clone();
    }
    Ok(())
}

pub(super) fn import(
    db: &Connection,
    req: &Call,
    mut payload: Value,
    files: Files,
    executable: Modes,
) -> Result<Plan> {
    let mut bundle = manifest::decode(&files, &executable)?;
    check_selection(&req.body, &bundle)?;
    let ws = parameter(req, "workspace_id")?;
    let transfer = new_id("transfer");
    let policy = req.body["conflict_policy"].as_str().unwrap_or("reject");
    let mut names = json!({});
    bundle["selection"] = req.body["selection"].clone();
    for key in [
        "configuration",
        "agents",
        "skills",
        "memories",
        "workflows",
        "sessions",
    ] {
        if !selected(&bundle, key) {
            bundle[key] = if key == "configuration" {
                Value::Null
            } else {
                json!([])
            };
        }
    }
    if LOCAL.iter().any(|name| selected(&bundle, name)) {
        let mut local = configuration::preview_import(db, ws, &bundle, &transfer, policy)?;
        if let Some(stamp) = local
            .as_object_mut()
            .ok_or_else(invalid)?
            .remove("_configuration_base_digest")
        {
            payload["configuration_base_digest"] = stamp;
        }
        extend(&mut names, local)?;
    }
    if selected(&bundle, "workflows") {
        extend(
            &mut names,
            workflows::preview_import(db, ws, &bundle, &transfer, policy)?,
        )?;
    }
    for conversation in list(&bundle, "sessions")? {
        let data = &conversation["session"];
        names[field(data, "id")?] = data["title"].clone();
    }
    payload["names"] = names;
    payload["selection"] = req.body["selection"].clone();
    payload["transfer_id"] = json!(transfer);
    payload["conflict_policy"] = json!(policy);
    Ok(Plan {
        payload,
        versions: vec![],
        max: max_size(db)?,
        files,
        executable,
    })
}
