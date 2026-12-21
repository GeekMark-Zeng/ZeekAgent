use super::*;

fn binding(lease: &JobLease) -> Result<Value> {
    Ok(
        json!({"job":lease.job_id,"worker":lease.worker,"attempt":lease.attempt,"token":lease.token,
        "workspace":lease.workspace_id,"payload_digest":digest(&lease.payload)?}),
    )
}

fn check(db: &Connection, req: &Call) -> Result<JobLease> {
    let bound = &req.prepared["worker"];
    let id = field(bound, "job")?;
    let (raw, snapshot, policy): (String, String, String) = db
        .query_row(
            "SELECT payload_json,snapshot_json,recovery_policy
        FROM zeek_jobs WHERE id=? AND kind='workspace_import'",
            [id],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        )
        .optional()?
        .ok_or_else(conflict)?;
    let payload: Value = serde_json::from_str(&raw)?;
    if bound["payload_digest"] != digest(&payload)? || bound["workspace"] != payload["workspace_id"]
    {
        return Err(conflict());
    }
    let lease = JobLease {
        epoch: req.epoch.clone(),
        job_id: id.into(),
        kind: "workspace_import".into(),
        worker: field(bound, "worker")?.into(),
        token: field(bound, "token")?.into(),
        attempt: bound["attempt"].as_i64().ok_or_else(conflict)?,
        recovery_policy: policy,
        run_id: None,
        session_id: None,
        workspace_id: Some(field(bound, "workspace")?.into()),
        payload,
        snapshot: serde_json::from_str(&snapshot)?,
    };
    conversations::verify_transfer(db, req, &lease)?;
    Ok(lease)
}

fn receipt(db: &Connection, job: &JobLease) -> Result<Option<Value>> {
    let previous: Option<(String, String)> = db
        .query_row(
            "SELECT binding,counts FROM zeek_imported_declarations WHERE job_id=?",
            [&job.job_id],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()?;
    if let Some((binding, counts)) = previous {
        if binding != digest(&job.payload)? {
            return Err(conflict());
        }
        return Ok(Some(serde_json::from_str(&counts)?));
    }
    Ok(None)
}

fn aliases(bundle: &Value, payload: &Value, key: &str) -> Result<BTreeMap<String, String>> {
    let mut answer = BTreeMap::new();
    let mut by_name = BTreeMap::new();
    for row in list(bundle, key)? {
        let id = field(row, "source_id")?;
        let qualified = field(row, "qualified_name")?;
        let alias = field(&payload["names"], id)?;
        for source in [id, qualified] {
            if answer.insert(source.to_owned(), alias.to_owned()).is_some() {
                return Err(conflict());
            }
        }
        let name = field(&row["definition"], "name")?;
        by_name
            .entry(name)
            .and_modify(|v| *v = None)
            .or_insert(Some(alias));
    }
    for (name, alias) in by_name {
        if let Some(value) = alias
            && answer.insert(name.to_owned(), value.to_owned()).is_some()
        {
            return Err(conflict());
        }
    }
    Ok(answer)
}

fn remap(values: &mut Value, aliases: &BTreeMap<String, String>) -> Result<()> {
    for item in values.as_array_mut().ok_or_else(conflict)? {
        if let Some(target) = aliases.get(item.as_str().ok_or_else(conflict)?) {
            *item = json!(target);
        }
    }
    Ok(())
}

fn unpack_skill(
    scope: &Scope,
    row: &Value,
    name: &str,
    files: &Files,
    changes: &mut Vec<Change>,
) -> Result<Entry> {
    let mut definition = skills::normalized(row["definition"].clone())?;
    let directory = scope.file(&format!("skills/{name}"));
    if scope.directory(&directory)? {
        return Err(conflict());
    }
    let mut paths = BTreeSet::new();
    let mut checked = false;
    let descriptors = row["files"].as_array().ok_or_else(conflict)?;
    if descriptors.len() > 10000 {
        return Err(too_large());
    }
    for item in descriptors {
        let path = field(item, "path")?;
        let relative = path
            .strip_prefix("skills/")
            .and_then(|tail| tail.split_once('/'))
            .ok_or_else(conflict)?
            .1;
        let bytes = files.get(path).ok_or_else(conflict)?;
        if item["digest"] != files::hash(Some(bytes)) || item["byte_length"] != bytes.len() {
            return Err(conflict());
        }
        if relative == "SKILL.md" {
            if checked || skills::package_definition(bytes)? != definition {
                return Err(conflict());
            }
            checked = true;
        } else {
            if !paths.insert(relative.to_owned()) {
                return Err(conflict());
            }
            changes.push(Change::asset(
                scope.clone(),
                format!("{directory}/{relative}"),
                bytes,
                item["executable"].as_bool().ok_or_else(conflict)?,
            )?);
        }
    }
    if !checked {
        return Err(conflict());
    }
    definition["name"] = json!(name);
    let data = skills::encode(&definition)?;
    let path = format!("{directory}/SKILL.md");
    let source = Source {
        scope: Some(scope),
        layer: "workspace_zeek",
        path: Some(path.clone()),
        digest: files::hash(Some(&data)),
    };
    changes.push(Change::from_bytes(scope.clone(), path, None, Some(data))?);
    skills::build(source, definition, paths.into_iter().collect())
}

fn unpack_agent(
    scope: &Scope,
    row: &Value,
    name: &str,
    skills: &BTreeMap<String, String>,
    agents: &BTreeMap<String, String>,
    changes: &mut Vec<Change>,
) -> Result<Entry> {
    let mut definition = agents::resolve(&agents::normalized(row["definition"].clone())?)?;
    definition["name"] = json!(name);
    definition["model_ref"] = Value::Null;
    // The user's explicit enable action may subsequently choose a different
    // permission. An archive cannot silently install writable privileges.
    definition["permission"] = json!("workspace_readonly");
    remap(&mut definition["skills"], skills)?;
    remap(&mut definition["delegation"]["template_refs"], agents)?;
    let key = agents::identity(name, "workspace_zeek", scope.id.as_deref())?;
    let path = scope.file(&format!("agents/{key}.yaml"));
    let data = yaml::encode(&definition)?;
    let source = Source {
        scope: Some(scope),
        layer: "workspace_zeek",
        path: Some(path.clone()),
        digest: files::hash(Some(&data)),
    };
    changes.push(Change::from_bytes(scope.clone(), path, None, Some(data))?);
    agents::build(source, definition)
}

fn plan(
    db: &Connection,
    lease: &JobLease,
    bundle: &Value,
    files: &Files,
    mut req: Call,
) -> Result<(Call, Vec<Change>)> {
    let data = &lease.payload;
    let id = field(data, "workspace_id")?;
    let scope = workspace(db, id, true)?;
    let names = preview_import(
        db,
        id,
        bundle,
        field(data, "transfer_id")?,
        field(data, "conflict_policy")?,
    )?;
    let mut changes = vec![];
    let mut entries = vec![];
    let mut counts = json!({});
    if selected(data, "configuration") {
        let original = read(&scope)?;
        if original.digest != data["configuration_base_digest"]
            || original.digest != names["_configuration_base_digest"]
        {
            return Err(conflict());
        }
        let doc = merged(&original, &bundle["configuration"])?;
        changes.push(original.write(&doc)?);
        counts["configuration"] = json!(1);
    }
    let skills = aliases(bundle, data, "skills")?;
    let agents = aliases(bundle, data, "agents")?;
    for (key, kind) in [("skills", "skill"), ("agents", "agent")] {
        if !selected(data, key) {
            continue;
        }
        let prior = catalog::load(db, kind, Some(id))?;
        let incoming = list(bundle, key)?;
        counts[key] = json!(incoming.len());
        for item in incoming {
            let source = field(item, "source_id")?;
            let name = field(&names, source)?;
            if data["names"][source] != name {
                return Err(conflict());
            }
            let mut row = if kind == "skill" {
                unpack_skill(&scope, item, name, files, &mut changes)?
            } else {
                unpack_agent(&scope, item, name, &skills, &agents, &mut changes)?
            };
            if prior.get(row.id()).is_some_and(|v| !v.deleted) {
                return Err(conflict());
            }
            row.enabled = Some(false);
            row.prepare(prior.get(row.id()), &req.now)?;
            entries.push(row);
        }
    }
    for item in &changes {
        if !item.matches(false)? {
            return Err(conflict());
        }
    }
    let memories = list(bundle, "memories")?;
    if selected(data, "memories") {
        counts["memories"] = json!(memories.len())
    }
    req.prepared = json!({"worker":binding(lease)?,"rows":entries,"facts":memories,"counts":counts,
        "source_workspace":field(&bundle["workspace"],"id")?});
    Ok((req, changes))
}

pub(crate) fn publish(db: &Connection, req: &Call, revisions: &[Revision]) -> Result<Reply> {
    let lease = check(db, req)?;
    let data = &lease.payload;
    let workspace = field(data, "workspace_id")?;
    if receipt(db, &lease)?.is_some() {
        return Err(conflict());
    }
    let mut counts = json!({});
    for key in GROUPS {
        if selected(data, key) {
            counts[key] = json!(0);
        }
    }
    if revisions.len() != usize::from(selected(data, "configuration")) {
        return Err(conflict());
    }
    if let Some(revision) = revisions.first() {
        if revision.scope.id.as_deref() != Some(workspace) {
            return Err(conflict());
        }
        document::publish(db, req, revision, true)?;
        counts["configuration"] = json!(1);
    }
    for value in req.prepared["rows"].as_array().ok_or_else(conflict)? {
        let row: Entry = serde_json::from_value(value.clone())?;
        let key = match row.kind.as_str() {
            "agent" => "agents",
            "skill" => "skills",
            _ => return Err(forbidden()),
        };
        if !selected(data, key)
            || row.owner != workspace
            || row.layer != "workspace_zeek"
            || row.enabled != Some(false)
            || row.value["enabled"] != false
            || row.deleted
            || row.blocked
        {
            return Err(forbidden());
        }
        if db
            .prepare_cached(
                "SELECT 1 FROM zeek_config_resources WHERE owner=? AND name=? AND kind=?
            AND deleted=0 AND layer<>'plugin'",
            )?
            .exists(params![workspace, row.name, row.kind])?
        {
            return Err(conflict());
        }
        row.publish(db, req)?;
        counts[key] = json!(counts[key].as_u64().ok_or_else(conflict)? + 1);
    }
    if selected(data, "memories") {
        let items = req.prepared["facts"].as_array().ok_or_else(conflict)?;
        counts["memories"] = json!(memory::transfer::apply(
            db,
            req,
            data,
            field(&req.prepared, "source_workspace")?,
            items
        )?);
    }
    if counts != req.prepared["counts"] {
        return Err(conflict());
    }
    db.execute(
        "INSERT INTO zeek_imported_declarations(job_id,binding,counts) VALUES(?,?,?)",
        params![lease.job_id, digest(data)?, counts.to_string()],
    )?;
    Ok(Reply::json(200, counts))
}

pub(crate) async fn import_workspace(
    store: &Store,
    lease: &JobLease,
    bundle: &Value,
    files: &Files,
) -> Result<Value> {
    if lease.kind != "workspace_import"
        || bundle["selection"] != lease.payload["selection"]
        || lease.epoch != store.epoch()
    {
        return Err(forbidden());
    }
    let mut req = Call::new(IMPORT);
    req.epoch = lease.epoch.clone();
    let data = bundle.clone();
    let files = files.clone();
    let task = lease.clone();
    let pending = store
        .read(move |db| {
            conversations::verify_transfer(db, &req, &task)?;
            if let Some(saved) = receipt(db, &task)? {
                return Ok(Err(saved));
            }
            Ok(Ok(plan(db, &task, &data, &files, req)?))
        })
        .await?;
    let (request, changes) = match pending {
        Err(done) => return Ok(done),
        Ok(changes) => changes,
    };
    let result = if changes.is_empty() {
        store.write(move |db| publish(db, &request, &[])).await?
    } else {
        journal::commit(store, request, None, changes).await?
    };
    Ok(result.body)
}
