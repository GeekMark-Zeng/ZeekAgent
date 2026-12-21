//! Installed packages own their component identities. An individual toggle
//! changes preference, never the package gate or a catalog approval.
use super::*;
use plans::Payload;

fn notice(db: &Connection, req: &Call, item: &Value) -> Result<()> {
    emit(
        db,
        req,
        "configuration.changed",
        json!({"resource_id":item["id"],"resource_kind":"plugin",
        "version":item["version"],"config_digest":digest(item)?}),
        json!({}),
    )?;
    Ok(())
}

fn component(
    p: &Payload,
    part: &Component,
    source: &Value,
    environment: Option<&Value>,
) -> Result<Entry> {
    let id = field(source, "component_id")?;
    let mut row = Entry {
        kind: part.kind.clone(),
        owner: p.workspace.key().into(),
        layer: "plugin".into(),
        name: part.name.clone(),
        relative_path: None,
        enabled: Some(true),
        deleted: false,
        blocked: false,
        value: json!({"id":id,"source":source,"diagnostics":[]}),
    };
    if part.kind == "skill" {
        row.value["definition"] = part.definition.clone();
        row.value["resource_paths"] = json!(part.assets);
        row.value["diagnostics"] = skills::warnings(&part.definition);
        row.value["overridden_sources"] = json!([]);
    } else if part.kind == "mcp" {
        let mut connection = part.definition["connection"].clone();
        if connection["transport"] == "stdio" {
            if matches!(
                connection["command"].as_str(),
                Some("python" | "python3" | "${PLUGIN_PYTHON}")
            ) {
                let env = environment.ok_or_else(dependency)?;
                connection["command"] = env["python"].clone();
                connection["args"]
                    .as_array_mut()
                    .ok_or_else(conflict)?
                    .insert(0, json!("-B"));
            }
            let dir = connection["cwd"].as_str().unwrap_or(".");
            let mut root = p.destination.root.join(&p.target);
            if dir != "." {
                archive::normal(dir)?;
                root.push(dir);
            }
            connection["cwd"] = json!(public_path(&root)?);
        }
        row.value["authorization_status"] = json!(if matches!(
            connection["auth"]["type"].as_str(),
            Some("oauth2" | "bearer")
        ) {
            "required"
        } else {
            "not_required"
        });
        row.value["name"] = json!(part.name);
        row.value["description"] = part.definition["description"].clone();
        row.value["connection"] = connection;
        row.enabled = Some(part.definition["enabled"] == true);
    } else {
        return Err(conflict());
    }
    Ok(row)
}

pub(super) fn install(
    db: &Connection,
    req: &Call,
    p: &Payload,
    identity: &Value,
    environment: Option<&Value>,
) -> Result<String> {
    let key = p.owner().unwrap_or("user");
    let source = json!({"scope":"plugin","scope_id":p.owner(),"path":public_path(&p.destination.root.join(&p.target))?,
        "qualified_name":format!("plugin:{key}:{}",p.name),"writable":false,"digest":p.package.digest});
    let id = new_id("plugin");
    let item = json!({"id":id,"version":1,"created_at":req.now,"updated_at":req.now,"enabled":true,
        "name":p.name,"package_version":p.package.version,"package_digest":p.package.digest,
        "components":p.components,"source":source,"environment_id":p.environment,"diagnostics":[],"status":"installed"});
    validation::check("Plugin", &item)?;
    db.execute("INSERT INTO zeek_plugins(id,owner,name,plan_id,version,deleted,blocked,snapshot_json,identity,executable_paths)
        VALUES(?,?,?,?,1,0,0,?,?,?)",params![id,p.workspace.key(),p.name,p.id,item.to_string(),identity.to_string(),
            serde_json::to_string(&p.package.executable_paths)?])?;
    if p.package.components.len() != p.components.len() {
        return Err(conflict());
    }
    for (part, source) in p.package.components.iter().zip(&p.components) {
        let enabled = if part.kind == "workflow" {
            crate::workflows::publish_plugin_template(
                db,
                req,
                p.owner(),
                &id,
                source,
                &part.definition,
                true,
            )?;
            false
        } else {
            let mut entry = component(p, part, source, environment)?;
            entry.prepare(None, &req.now)?;
            entry.publish(db, req)?;
            entry.enabled == Some(true)
        };
        db.execute(
            "INSERT INTO zeek_plugin_parts(id,plugin_id,kind,enabled) VALUES(?,?,?,?)",
            params![field(source, "component_id")?, id, part.kind, enabled],
        )?;
    }
    notice(db, req, &item)?;
    Ok(id)
}

struct Plugin {
    id: String,
    owner: String,
    blocked: bool,
    version: i64,
    snapshot: Value,
    identity: Value,
    executable: BTreeSet<String>,
}

impl Plugin {
    fn load(db: &Connection, id: &str) -> Result<Self> {
        let (owner,blocked,revision,raw,identity,files):(String,bool,i64,String,String,String)=db.query_row(
            "SELECT owner,blocked,version,snapshot_json,identity,executable_paths FROM zeek_plugins
                WHERE id=? AND deleted=0",[id],
            |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?,r.get(5)?)))
            .optional()?.ok_or_else(Error::missing)?;
        let value: Value = serde_json::from_str(&raw)?;
        if value["id"] != id
            || value["version"] != revision
            || value["source"]["scope"] != "plugin"
            || value["source"]["scope_id"].as_str().unwrap_or("") != owner
        {
            return Err(conflict());
        }
        Ok(Self {
            id: id.into(),
            owner,
            blocked,
            version: revision,
            snapshot: value,
            identity: serde_json::from_str(&identity)?,
            executable: serde_json::from_str(&files)?,
        })
    }
    fn scope(&self) -> Option<&str> {
        (!self.owner.is_empty()).then_some(&self.owner)
    }
    fn verified(&self, profile: &Path, limits: &Limits) -> Result<()> {
        let root = Path::new(field(&self.snapshot["source"], "path")?);
        let expected = PathBuf::from(public_path(profile)?)
            .join("plugins")
            .join(self.scope().unwrap_or("user"));
        if root.parent() != Some(expected.as_path()) || self.identity.is_null() {
            return Err(forbidden());
        }
        let bound = Scope {
            id: None,
            root: root.into(),
            identity: self.identity.clone(),
            location_epoch: 0,
        };
        let _pins = bound.pin_root()?;
        let mut archive = Archive::capture(root, limits, true)?;
        #[cfg(windows)]
        {
            archive.executable = self.executable.clone();
        }
        if archive.executable != self.executable
            || archive.digest()? != self.snapshot["package_digest"]
        {
            return Err(conflict());
        }
        Ok(())
    }
    fn adjust(
        &self,
        db: &Connection,
        req: &Call,
        enabled: bool,
        deleted: bool,
        blocked: bool,
    ) -> Result<Reply> {
        let active = enabled && !blocked && !deleted;
        let owner = self.scope();
        if deleted {
            crate::workflows::retire_plugin(db, req, owner, &self.id)?;
        } else {
            crate::workflows::set_plugin_enabled(db, req, owner, &self.id, active)?;
        }
        for kind in ["skill", "mcp"] {
            let entries = catalog::load(db, kind, owner)?;
            let mut statement = db.prepare_cached(
                "SELECT id,enabled FROM zeek_plugin_parts WHERE plugin_id=? AND kind=?",
            )?;
            let mut members = statement.query(params![self.id, kind])?;
            while let Some(member) = members.next()? {
                let id = member.get::<_, String>(0)?;
                let old = entries
                    .get(&id)
                    .filter(|e| e.layer == "plugin" && e.owner == self.owner && !e.deleted)
                    .ok_or_else(conflict)?;
                if deleted {
                    mutations::require_unused(db, old)?;
                }
                let mut row = old.clone();
                row.enabled = Some(active && member.get::<_, bool>(1)?);
                row.deleted = deleted;
                if row.prepare(Some(old), &req.now)? {
                    row.publish(db, req)?;
                }
            }
        }
        let mut next = self.snapshot.clone();
        let v = self.version.checked_add(1).ok_or_else(conflict)?;
        next["enabled"] = json!(active);
        next["version"] = json!(v);
        next["updated_at"] = json!(req.now);
        next["status"] = json!(if blocked {
            "unavailable"
        } else if active {
            "installed"
        } else {
            "disabled"
        });
        next["diagnostics"] = if blocked {
            json!([diagnostic(
                "plugin_integrity_failed",
                "error",
                "The package contents or directory identity changed. Reinstall from a reviewed source.",
                json!({})
            )])
        } else {
            json!([])
        };
        if db.execute(
            "UPDATE zeek_plugins SET version=version+1,blocked=?,deleted=?,snapshot_json=?
            WHERE id=? AND version=? AND deleted=0",
            params![blocked, deleted, next.to_string(), self.id, self.version],
        )? != 1
        {
            return Err(stale());
        }
        notice(db, req, &next)?;
        Ok(if deleted {
            Reply::empty(204)
        } else {
            Reply::json(200, next).version(v)
        })
    }
}

pub(in crate::configuration::resources) async fn check_installed(
    store: &Store,
    owner: Option<&str>,
    kind: Option<&str>,
) -> Result<()> {
    let owner = owner.map(str::to_owned);
    let kind = kind.map(str::to_owned);
    let (items,limits)=store.read(move|db|{
        let mut stmt=db.prepare_cached("SELECT id FROM zeek_plugins p WHERE owner IN ('',?1) AND deleted=0 AND blocked=0
            AND (?2 IS NULL OR EXISTS(SELECT 1 FROM zeek_plugin_parts c WHERE c.plugin_id=p.id AND c.kind=?2))")?;
        let ids=stmt.query_map(params![owner,kind],|r|r.get::<_,String>(0))?.collect::<rusqlite::Result<Vec<_>>>()?;
        let items=ids.into_iter().map(|id|Plugin::load(db,&id)).collect::<Result<Vec<_>>>()?;
        let limits=if items.is_empty(){None}else{Some(Limits::get(db)?)};
        Ok((items,limits))
    }).await?;
    let Some(limits) = limits else { return Ok(()) };
    let profile = store.directory().to_owned();
    let invalid = tokio::task::spawn_blocking(move || {
        items
            .into_iter()
            .filter(|item| item.verified(&profile, &limits).is_err())
            .collect::<Vec<_>>()
    })
    .await
    .map_err(|_| Error::unavailable())?;
    if invalid.is_empty() {
        return Ok(());
    }
    let mut req = Call::new("rejectModifiedPlugins");
    req.epoch = store.epoch().to_owned();
    store
        .write(move |db| {
            for item in invalid {
                let current = Plugin::load(db, &item.id)?;
                if current.blocked {
                    continue;
                }
                if item.version != current.version {
                    return Err(stale());
                }
                current.adjust(db, &req, false, false, true)?;
            }
            Ok(())
        })
        .await?;
    super::super::prune_mcp(store, None).await
}

pub(in crate::configuration::resources) fn change_component(
    db: &Connection,
    req: &Call,
    row: &Entry,
) -> Result<Reply> {
    if row.layer != "plugin"
        || !req.operation.starts_with("patch")
        || req.body.as_object().is_none_or(|v| v.len() != 1)
        || !req.body["enabled"].is_boolean()
    {
        return Err(forbidden());
    }
    if req.version != Some(row.version()) {
        return Err(stale());
    }
    let id: String = db
        .query_row(
            "SELECT plugin_id FROM zeek_plugin_parts WHERE id=? AND kind=?",
            params![row.id(), row.kind],
            |r| r.get(0),
        )
        .optional()?
        .ok_or_else(Error::missing)?;
    let owner = Plugin::load(db, &id)?;
    if owner.owner != row.owner || owner.blocked {
        return Err(conflict());
    }
    let enable = req.body["enabled"] == true;
    if db.execute(
        "UPDATE zeek_plugin_parts SET enabled=? WHERE id=? AND plugin_id=? AND enabled<>?",
        params![enable, row.id(), id, enable],
    )? == 0
    {
        return Ok(Reply::json(200, row.value.clone()).version(row.version()));
    }
    let mut next = row.clone();
    next.enabled = Some(enable && owner.snapshot["enabled"] == true);
    if !next.prepare(Some(row), &req.now)? {
        next.value["version"] = json!(row.version().checked_add(1).ok_or_else(conflict)?);
        next.value["updated_at"] = json!(req.now);
    }
    next.publish(db, req)?;
    Ok(Reply::json(200, next.value.clone()).version(next.version()))
}

pub(in crate::configuration::resources) fn retire_workspace(
    db: &Connection,
    req: &Call,
    owner: &str,
) -> Result<()> {
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_installation_plans WHERE owner=? AND status='executing'",
        )?
        .exists([owner])?
    {
        return Err(conflict());
    }
    let mut stmt = db.prepare_cached("SELECT id FROM zeek_plugins WHERE owner=? AND deleted=0")?;
    let ids = stmt
        .query_map([owner], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for id in ids {
        Plugin::load(db, &id)?.adjust(db, req, false, true, false)?;
    }
    Ok(())
}

pub(in crate::configuration::resources) fn require_current(
    db: &Connection,
    entry: &Entry,
) -> Result<()> {
    if entry.layer=="plugin"&&!db.prepare_cached("SELECT 1 FROM zeek_plugins p JOIN zeek_plugin_parts c
        ON c.plugin_id=p.id WHERE c.id=? AND c.kind=? AND p.owner=? AND p.deleted=0 AND p.blocked=0")?
        .exists(params![entry.id(),entry.kind,entry.owner])?{return Err(conflict())}
    Ok(())
}

fn list(db: &Connection, req: &Call) -> Result<Reply> {
    let owner = req.query.get("workspace_id");
    let page = crate::conversations::pages::Page::start(db, req, json!(["plugin", owner]))?;
    let mut stmt = db.prepare_cached(
        "SELECT id,position,body FROM zeek_catalog_versions
        WHERE kind='plugin' AND revision<=?1 AND (superseded IS NULL OR superseded>?1)
          AND owner IN ('',?2) AND deleted=0 AND (position,id)>(?3,?4)
        ORDER BY position,id LIMIT ?5",
    )?;
    let mut rows = stmt.query(params![
        page.catalog(),
        owner,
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
        next = Some((row.get(1)?, row.get(0)?));
    }
    page.finish(db, items, None)
}

pub(super) async fn dispatch(store: &Store, req: Call) -> Result<Reply> {
    let root = store.directory().to_owned();
    let owner = if req.operation == "listPlugins" {
        req.query.get("workspace_id").cloned()
    } else {
        let id = parameter(&req, "plugin_id")?.to_owned();
        store
            .read(move |db| Ok(Plugin::load(db, &id)?.scope().map(str::to_owned)))
            .await?
    };
    check_installed(store, owner.as_deref(), None).await?;
    if req.operation == "listPlugins" || req.operation == "getPlugin" {
        return store
            .read(move |db| {
                Scope::load(db, &root, owner.as_deref(), false)?;
                if req.operation == "listPlugins" {
                    return list(db, &req);
                }
                let item = Plugin::load(db, parameter(&req, "plugin_id")?)?;
                Ok(Reply::json(200, item.snapshot).version(item.version))
            })
            .await;
    }
    let result = store
        .write(move |db| {
            let item = Plugin::load(db, parameter(&req, "plugin_id")?)?;
            Scope::load(db, &root, item.scope(), true)?;
            if item.scope() != owner.as_deref() {
                return Err(conflict());
            }
            if req.version != Some(item.version) {
                return Err(stale());
            }
            let delete = req.operation == "deletePlugin";
            let enable = if delete {
                false
            } else {
                validation::check("PluginPatch", &req.body)?;
                req.body["enabled"] == true
            };
            if enable && item.blocked {
                return Err(conflict());
            }
            item.adjust(db, &req, enable, delete, item.blocked)
        })
        .await?;
    super::super::prune_mcp(store, None).await?;
    Ok(result)
}
