use super::*;
use std::collections::BTreeMap;

fn document_hash(source: &Value) -> String {
    let mut doc = source.clone();
    if let Some(items) = doc.as_object_mut() {
        items.remove("display");
    }
    digest(&doc)
}

fn read(db: &Connection, id: &str) -> Result<Option<Value>> {
    let raw:Option<String>=db.prepare_cached(
        "SELECT json_object('source',json(snapshot_json),'document',json(document_json),'owner',owner,'path',path,
                'hash',source_digest,'revision',revision,'deleted',deleted,'enabled',enabled_override)
           FROM zeek_workflows WHERE id=?"
    )?.query_row([id],|r|r.get(0)).optional()?;
    let Some(data) = raw else { return Ok(None) };
    let row: Value = serde_json::from_str(&data)?;
    if row["source"]["id"] != id || row["revision"] != row["source"]["version"] {
        return Err(conflict());
    }
    Ok(Some(row))
}

pub(super) fn item(db: &Connection, id: &str) -> Result<Value> {
    let row = read(db, id)?
        .filter(|row| row["deleted"] == 0)
        .ok_or_else(Error::missing)?;
    let owner = row["owner"].as_str().filter(|s| !s.is_empty());
    configuration::unlocked(db, owner.unwrap_or(""))?;
    if let Some(id) = owner {
        conversations::current(db, "workspace", id)?;
    }
    Ok(row)
}

pub(super) fn owner(db: &Connection, req: &Call) -> Result<Option<String>> {
    if let Some(id) = req.parameter("workflow_id") {
        return Ok(item(db, id)?["owner"]
            .as_str()
            .filter(|s| !s.is_empty())
            .map(String::from));
    }
    if req.operation == "createWorkflow" {
        let scope = &req.body["write_scope"];
        ensure_fields(scope, &["scope", "workspace_id"])?;
        return match field(scope, "scope")? {
            "user" if scope["workspace_id"].is_null() => Ok(None),
            "workspace" => Ok(Some(field(scope, "workspace_id")?.into())),
            _ => Err(forbidden()),
        };
    }
    if req.operation == "validateWorkflow" {
        return Ok(req.body["workspace_id"].as_str().map(String::from));
    }
    Ok(req.query.get("workspace_id").cloned())
}

pub(super) fn metadata(source: &Value) -> Result<(String, String)> {
    let display = &source["display"];
    let name = display
        .get("name")
        .map_or_else(|| field(source, "id"), |_| field(display, "name"))?;
    let description = display
        .get("description")
        .map_or(Ok(""), |v| v.as_str().ok_or_else(invalid))?;
    Ok((name.to_string(), description.to_owned()))
}

#[derive(serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
struct Update {
    document: Value,
    id: String,
    owner: Option<String>,
    path: String,
    location: String,
    expected: i64,
    hash: String,
    enabled: bool,
    remove: bool,
    version: Option<Value>,
    dependencies: Option<Value>,
}

impl Update {
    fn validate(&self, db: &Connection) -> Result<()> {
        if self.id != source_id(field(&self.document, "id")?, self.owner.as_deref()) {
            return Err(conflict());
        }
        if let Some(v) = &self.version {
            let graph = compile(&self.document)?;
            let binding = dependencies::freeze(db, &graph, self.owner.as_deref(), &self.id)?;
            if self.dependencies.as_ref() != Some(&binding)
                || v["workflow_id"] != self.id
                || v["document"] != *graph.document()
                || v["document_digest"] != graph.document_digest()
                || v["compiled_graph_digest"] != graph.fingerprint(&binding["digests"])
                || v["resource_digests"] != binding["digests"]
                || self.remove
            {
                return Err(conflict());
            }
        }
        Ok(())
    }

    fn apply(&self, db: &Connection, req: &Call) -> Result<Value> {
        let prior = read(db, &self.id)?;
        if prior
            .as_ref()
            .and_then(|v| v["revision"].as_i64())
            .unwrap_or(0)
            != self.expected
        {
            return Err(stale());
        }
        let previous = prior.unwrap_or(Value::Null);
        let old = &previous["source"];
        let current = if self.remove {
            Value::Null
        } else if let Some(v) = &self.version {
            v["id"].clone()
        } else if document_hash(&previous["document"]) == document_hash(&self.document)
            && previous["deleted"] == 0
        {
            old["current_version_id"].clone()
        } else {
            Value::Null
        };
        let doc = field(&self.document, "id")?;
        let (name, description) = metadata(&self.document)?;
        let kinds = self.document["nodes"]
            .as_object()
            .ok_or_else(invalid)?
            .values()
            .map(|spec| field(spec, "type"))
            .collect::<Result<BTreeSet<_>>>()?;
        let version = self.expected.checked_add(1).ok_or_else(conflict)?;
        let qualified = self
            .owner
            .as_ref()
            .map(|ws| format!("workspace:{ws}:{doc}"))
            .unwrap_or_else(|| format!("user:{doc}"));
        let source = json!({"scope":if self.owner.is_some(){"workspace_zeek"}else{"user_zeek"},
            "scope_id":self.owner,"path":self.location,"qualified_name":qualified,"writable":true,"digest":self.hash});
        let response = json!({"id":self.id,"version":version,"created_at":old["created_at"].as_str().unwrap_or(&req.now),
            "updated_at":req.now,"name":name,"description":description,"enabled":self.enabled&&!self.remove&&current.is_string(),
            "source":source,"current_version_id":current,"node_types":kinds});
        if (self.remove || self.enabled && current.is_null())
            && db
                .prepare_cached(
                    "SELECT 1 FROM zeek_workflow_runs r JOIN zeek_runs t ON r.run_id=t.id
             JOIN zeek_workflow_versions v ON v.id=r.version_id
             WHERE v.workflow_id=? AND t.status NOT IN ('succeeded','failed','cancelled')",
                )?
                .exists([&self.id])?
        {
            return Err(conflict());
        }
        if self.remove {
            require_unused(db, "workflow", &self.id)?;
        }
        let stored=db.execute(
            "INSERT INTO zeek_workflows(id,owner,path,document_id,document_json,source_digest,
                revision,enabled_override,deleted,snapshot_json) VALUES(?,?,?,?,?,?,?,?,?,?)
             ON CONFLICT(id) DO UPDATE SET path=excluded.path,document_json=excluded.document_json,
                source_digest=excluded.source_digest,revision=excluded.revision,
                enabled_override=excluded.enabled_override,deleted=excluded.deleted,snapshot_json=excluded.snapshot_json
                WHERE zeek_workflows.revision=excluded.revision-1 AND zeek_workflows.owner=excluded.owner",
            params![self.id,self.owner.as_deref().unwrap_or_default(),self.path,doc,self.document.to_string(),
                self.hash,version,self.enabled,self.remove,response.to_string()])?;
        if stored != 1 {
            return Err(stale());
        }
        if let (Some(v), Some(data)) = (&self.version, &self.dependencies) {
            save_version(db, &self.id, v, data)?;
        }
        crate::emit(
            db,
            req,
            "configuration.changed",
            json!({"resource_kind":"workflow","resource_id":self.id,"version":version,
                "config_digest":self.hash}),
            json!({}),
        )?;
        Ok(response)
    }
}

pub(crate) fn publish(db: &Connection, req: &Call) -> Result<Reply> {
    if db.is_autocommit() || !WRITES.contains(&req.operation.as_str()) {
        return Err(conflict());
    }
    let update: Update = serde_json::from_value(req.prepared["workflow"].clone())?;
    update.validate(db)?;
    let body = update.apply(db, req)?;
    let url = format!("/api/v1/workflows/{}", update.id);
    match req.operation.as_str() {
        "deleteWorkflow" => Ok(Reply::empty(204)),
        "createWorkflowVersion" => {
            let version = update.version.ok_or_else(conflict)?;
            let location = format!("{url}/versions/{}", field(&version, "id")?);
            Ok(Reply::json(201, version.clone())
                .version(version["version"].as_i64().ok_or_else(conflict)?)
                .location(location))
        }
        "createWorkflow" => Ok(Reply::json(201, body)
            .version(update.expected + 1)
            .location(url)),
        _ => versioned(body),
    }
}

fn proposal(db: &Connection, req: &Call, scope: Scope) -> Result<(Change, Update)> {
    let create = req.operation == "createWorkflow";
    let publish = req.operation == "createWorkflowVersion";
    let remove = req.operation == "deleteWorkflow";
    let mut document = if create {
        req.body["document"].clone()
    } else if publish {
        decode(&req.body["source"])?
    } else {
        Value::Null
    };
    let id = if create {
        source_id(field(&document, "id")?, scope.id.as_deref())
    } else {
        parameter(req, "workflow_id")?.to_owned()
    };
    let previous = read(db, &id)?.unwrap_or_default();
    let version = previous["revision"].as_i64().unwrap_or_default();
    if create && previous["deleted"] == 0 {
        return Err(conflict());
    }
    if !create {
        if previous["deleted"] != 0 || previous["owner"] != scope.key() {
            return Err(Error::missing());
        }
        if req.version.is_none() {
            return Err(Error::new(
                428,
                "precondition_required",
                "Supply an If-Match revision.",
            ));
        }
        if req.version != Some(version) {
            return Err(stale());
        }
        if !publish {
            document = previous["document"].clone()
        }
    }
    if create {
        ensure_fields(
            &req.body,
            &["name", "description", "write_scope", "document", "enabled"],
        )?;
        field(&req.body, "name")?;
    } else if publish {
        ensure_fields(&req.body, &["source"])?;
    } else if !remove {
        ensure_fields(&req.body, &["name", "description", "enabled"])?;
        if req.body.as_object().is_none_or(|v| v.is_empty()) {
            return Err(invalid());
        }
    }
    if !document.is_object() || document.get("display").is_some_and(|v| !v.is_object()) {
        return Err(invalid());
    }
    if field(&document, "id")? != previous["document"]["id"] && !create {
        return Err(conflict());
    }
    if !remove && !publish {
        for key in ["name", "description"] {
            if let Some(value) = req.body.get(key) {
                if !value.is_string() {
                    return Err(invalid());
                }
                document["display"][key] = value.clone();
            }
        }
        if create && document["display"].get("description").is_none() {
            document["display"]["description"] = json!("")
        }
    }
    let graph = compile(&document)?;
    let document = graph.document().clone();
    metadata(&document)?;
    let enabled = !remove && bool_field(&req.body, "enabled", !create && previous["enabled"] == 1)?;
    let issue = publish || create && enabled;
    if enabled && !issue && previous["source"]["current_version_id"].is_null() {
        return Err(Error::new(
            503,
            "dependency_unavailable",
            "First publish a compiled workflow version.",
        ));
    }
    let path = if create {
        scope.file(&format!("workflows/{id}.yaml"))
    } else {
        field(&previous, "path")?.to_owned()
    };
    let location = scope
        .root
        .join(&path)
        .to_str()
        .ok_or_else(conflict)?
        .to_owned();
    let before = scope.read(&path)?;
    if create && before.is_some()
        || !create
            && before
                .as_deref()
                .is_none_or(|b| bytes(b) != previous["hash"])
    {
        return Err(conflict());
    }
    let raw = configuration::encode_yaml(&document)?;
    let hash = bytes(&raw);
    let mut update = Update {
        document,
        id,
        owner: scope.id.clone(),
        path: path.clone(),
        location,
        expected: version,
        hash,
        enabled,
        remove,
        version: None,
        dependencies: None,
    };
    if issue {
        let (version, data) = issue_version(db, req, scope.id.as_deref(), &update.id, &graph)?;
        update.version = Some(version);
        update.dependencies = Some(data);
    }
    Ok((
        Change::from_bytes(scope, path, before, (!remove).then_some(raw))?,
        update,
    ))
}

pub(super) async fn change(
    store: &Store,
    req: Call,
    key: Option<RequestKey>,
    scope: Scope,
) -> Result<Reply> {
    if matches!(
        req.operation.as_str(),
        "createWorkflow" | "createWorkflowVersion"
    ) && key.is_none()
    {
        return Err(Error::invalid("An Idempotency-Key is required."));
    }
    let (mut req, change, update) = store
        .read(move |db| {
            let (change, update) = proposal(db, &req, scope)?;
            Ok((req, change, update))
        })
        .await?;
    req.prepared = json!({"workflow":update});
    configuration::publish_workflow(store, req, key, vec![change]).await
}

fn marker(db: &Connection, owner: &str) -> Result<i64> {
    Ok(db.prepare_cached(
        "SELECT coalesce(max(revision),0) FROM zeek_catalog_versions WHERE kind='workflow' AND owner=?"
    )?.query_row([owner],|r|r.get(0))?)
}

fn scan(db: &Connection, scope: &Scope) -> Result<Vec<Update>> {
    let owner = scope.key();
    let dir = scope.file("workflows");
    let available = scope
        .list(&dir)?
        .into_iter()
        .filter(|s| {
            let name = s.to_ascii_lowercase();
            name.ends_with(".yaml") || name.ends_with(".yml")
        })
        .collect::<Vec<_>>();
    if available.len() > 256 {
        return Err(Error::new(
            409,
            "capacity_exceeded",
            "Over 256 workflow definitions.",
        ));
    }
    let mut current = BTreeMap::new();
    for item in db
        .prepare_cached(
            "SELECT id FROM zeek_workflows WHERE owner=? AND deleted=0 AND plugin_id IS NULL",
        )?
        .query_map([owner], |r| r.get::<_, String>(0))?
    {
        let id = item?;
        let previous = read(db, &id)?.ok_or_else(conflict)?;
        current.insert(field(&previous, "path")?.to_owned(), previous);
    }
    let mut seen = BTreeSet::new();
    let mut changes = vec![];
    let mut total = 0;
    for filename in available {
        let path = format!("{dir}/{filename}");
        let data = scope.read(&path)?.ok_or_else(conflict)?;
        total += data.len();
        if total > 16 * 1024 * 1024 {
            return Err(convert(kernel::Error::Limit));
        }
        let hash = bytes(&data);
        if let Some(source) = current.get(&path)
            && source["hash"] == hash
        {
            if !seen.insert(field(&source["source"], "id")?.to_owned()) {
                return Err(conflict());
            }
            current.remove(&path);
            continue;
        }
        let parsed = decode_yaml(&data).and_then(|doc| compile(&doc));
        let Ok(graph) = parsed else { continue };
        let doc = graph.document();
        let id = source_id(field(doc, "id")?, scope.id.as_deref());
        if !seen.insert(id.clone()) {
            return Err(conflict());
        }
        let prior = read(db, &id)?.unwrap_or_default();
        metadata(doc)?;
        // Reusing a filename cannot transfer its other workflow's enabled
        // revision or erase the old owner's dependency checks. Leave that
        // identity in the retirement set until the complete scan is known.
        if current
            .get(&path)
            .is_some_and(|row| row["source"]["id"] == id)
        {
            current.remove(&path);
        }
        changes.push(Update {
            document: doc.clone(),
            id,
            owner: scope.id.clone(),
            path: path.clone(),
            location: scope.root.join(&path).to_str().ok_or_else(conflict)?.into(),
            expected: prior["revision"].as_i64().unwrap_or(0),
            hash,
            enabled: prior["enabled"] == 1,
            remove: false,
            version: None,
            dependencies: None,
        });
    }
    for (path, row) in current {
        let old = &row["source"];
        let id = field(old, "id")?.to_owned();
        if seen.contains(&id) {
            continue;
        }
        changes.insert(
            0,
            Update {
                document: row["document"].clone(),
                id,
                owner: scope.id.clone(),
                path,
                location: field(&old["source"], "path")?.into(),
                expected: row["revision"].as_i64().ok_or_else(conflict)?,
                hash: field(&row, "hash")?.into(),
                enabled: false,
                remove: true,
                version: None,
                dependencies: None,
            },
        );
    }
    Ok(changes)
}

pub(super) async fn refresh(store: &Store, owner: Option<String>, write: bool) -> Result<Scope> {
    let profile = store.directory().to_owned();
    let (scope, changes, seen) = store
        .read(move |db| {
            let mut scope = Scope::load(db, &profile, owner.as_deref(), write)?;
            configuration::unlocked(db, scope.key())?;
            scope.pin_identity()?;
            let seen = marker(db, scope.key())?;
            let changes = scan(db, &scope)?;
            Ok((scope, changes, seen))
        })
        .await?;
    if changes.is_empty() {
        return Ok(scope);
    }
    let profile = store.directory().to_owned();
    let mut req = Call::new("refreshWorkflows");
    req.epoch = store.epoch().to_owned();
    store
        .write(move |db| {
            configuration::unlocked(db, scope.key())?;
            scope.verify(db, &profile, write)?;
            if marker(db, scope.key())? != seen {
                return Err(conflict());
            }
            for change in changes {
                change.apply(db, &req)?;
            }
            Ok(scope)
        })
        .await
}

pub(super) fn list(db: &Connection, req: &Call) -> Result<Reply> {
    let versioned = req.operation == "listWorkflowVersions";
    let workspace = req.query.get("workspace_id").map(String::as_str);
    let id = if versioned {
        let key = parameter(req, "workflow_id")?;
        item(db, key)?;
        Some(key)
    } else {
        workspace
    };
    let page = Page::start(db, req, json!([id]))?;
    let mut query = db.prepare_cached(
        "SELECT position,id,body FROM zeek_catalog_versions
         WHERE kind=?1 AND revision<=?2 AND (superseded IS NULL OR superseded>?2)
          AND deleted=0 AND (owner=?3 OR (?4=0 AND owner='')) AND (position,id)>(?5,?6)
         ORDER BY position,id LIMIT ?7",
    )?;
    let mut rows = query.query(params![
        if versioned {
            "workflow_version"
        } else {
            "workflow"
        },
        page.catalog(),
        id,
        versioned,
        page.position,
        page.key,
        page.limit() + 1
    ])?;
    let mut items = vec![];
    let mut next = None;
    while let Some(row) = rows.next()? {
        if items.len() == page.limit() {
            return page.finish(db, items, next);
        }
        items.push(serde_json::from_str(&row.get::<_, String>(2)?)?);
        next = Some((row.get(0)?, row.get(1)?));
    }
    page.finish(db, items, None)
}

pub(super) fn issue_version(
    db: &Connection,
    req: &Call,
    owner: Option<&str>,
    id: &str,
    graph: &Graph,
) -> Result<(Value, Value)> {
    let data = dependencies::freeze(db, graph, owner, id)?;
    let serial: i64 = db
        .prepare_cached(
            "SELECT coalesce(max(version),0)+1 FROM zeek_workflow_versions WHERE workflow_id=?",
        )?
        .query_row([id], |r| r.get(0))?;
    let version = json!({"id":new_id("workflow_version"),"workflow_id":id,
        "version":serial,"created_at":req.now,"updated_at":req.now,"document":graph.document(),
        "document_digest":graph.document_digest(),"compiled_graph_digest":graph.fingerprint(&data["digests"]),
        "resource_digests":data["digests"],"compiler_version":kernel::COMPILER_VERSION});
    Ok((version, data))
}

pub(super) fn save_version(db: &Connection, workflow: &str, v: &Value, data: &Value) -> Result<()> {
    let id = field(v, "id")?;
    db.execute(
        "INSERT INTO zeek_workflow_versions(id,workflow_id,version,document_digest,graph_digest,
         snapshot_json,dependency_json,native_digest) VALUES(?1,?2,?3,?4,?5,?6,?7,?5)",
        params![
            id,
            workflow,
            v["version"].as_i64(),
            field(v, "document_digest")?,
            field(v, "compiled_graph_digest")?,
            v.to_string(),
            data.to_string()
        ],
    )?;
    for item in data["uses"].as_array().ok_or_else(conflict)? {
        db.execute(
            "INSERT INTO zeek_workflow_uses(version_id,kind,resource_id)VALUES(?,?,?)",
            params![id, item[0].as_str(), item[1].as_str()],
        )?;
    }
    Ok(())
}
