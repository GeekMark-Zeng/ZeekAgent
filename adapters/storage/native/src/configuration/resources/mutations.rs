//! The source snapshot is prepared without holding a database write lock.
//! Publication rechecks the exact identity and optimistic revision.
use super::*;
use rusqlite::{OptionalExtension, params};

fn expected(req: &Call, value: &Entry) -> Result<()> {
    if req.version != Some(value.version()) {
        return Err(
            Error::new(412, "version_conflict", "The resource version changed.")
                .details(json!({"current_version":value.version(),"expected_version":req.version})),
        );
    }
    Ok(())
}

fn enabled(req: &Call) -> Result<Option<bool>> {
    req.body
        .get("enabled")
        .map(|v| {
            v.as_bool()
                .ok_or_else(|| invalid("Expected an enabled flag."))
        })
        .transpose()
}

fn definition(kind: &str, data: Value) -> Result<Value> {
    if kind == "agent" {
        agents::normalized(data)
    } else {
        skills::normalized(data)
    }
}

fn existing<'a>(rows: &'a Entries, id: Option<&str>, req: &Call) -> Result<&'a Entry> {
    let row = rows
        .get(id.ok_or_else(Error::missing)?)
        .filter(|row| row.exists())
        .ok_or_else(Error::missing)?;
    expected(req, row)?;
    Ok(row)
}

pub(super) fn require_unused(db: &Connection, row: &Entry) -> Result<()> {
    let id = row.id();
    crate::workflows::require_unused(db, &row.kind, id)?;
    if row.kind == "mcp" {
        let mut tools = db.prepare_cached("SELECT id FROM zeek_mcp_tools WHERE server_id=?")?;
        for tool in tools.query_map([id], |r| r.get::<_, String>(0))? {
            crate::workflows::require_unused(db, "mcp_tool", &tool?)?;
        }
    }
    let mut active = db.prepare_cached(
        "SELECT 1 FROM zeek_runs r JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
         JOIN json_tree(c.snapshot_json) node ON node.key='id'
         WHERE r.status NOT IN ('succeeded','failed','cancelled') AND node.value=? LIMIT 1",
    )?;
    if active.exists([id])? {
        return Err(Error::new(
            409,
            "dependency_conflict",
            "An unfinished run uses this resource.",
        ));
    }
    if row.kind == "agent" {
        for entry in catalog::load(
            db,
            "agent",
            (!row.owner.is_empty()).then_some(row.owner.as_str()),
        )?
        .values()
        {
            if entry.id() != id
                && entry.exists()
                && entry.value["definition"]["delegation"]["template_refs"]
                    .as_array()
                    .is_some_and(|items| {
                        items.iter().any(|v| {
                            v == id || v == &row.name || *v == row.value["source"]["qualified_name"]
                        })
                    })
            {
                return Err(Error::new(
                    409,
                    "dependency_conflict",
                    "An agent still references this template.",
                ));
            }
        }
    }
    Ok(())
}

fn result(entry: Entry, create: bool) -> Result<Reply> {
    if entry.deleted {
        return Ok(Reply::empty(204));
    }
    let version = entry.version();
    let resource = if entry.kind == "mcp" {
        "mcp-servers".into()
    } else {
        format!("{}s", entry.kind)
    };
    let path = format!("/api/v1/{resource}/{}", entry.id());
    Ok(Reply::json(if create { 201 } else { 200 }, entry.value)
        .version(version)
        .location(path))
}

pub(super) fn publish(db: &Connection, req: &Call) -> Result<Reply> {
    let item: Entry = serde_json::from_value(req.prepared["resource"].clone())?;
    let create = req.operation.starts_with("create");
    let previous: Option<(i64, bool)> = db
        .query_row(
            "SELECT version,deleted FROM zeek_config_resources WHERE id=?",
            params![item.id()],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()?;
    if !create && !matches!(previous,Some((version,false)) if Some(version)==req.version)
        || create && previous.is_some_and(|(_, deleted)| !deleted)
    {
        return Err(conflict());
    }
    if item.deleted {
        require_unused(db, &item)?;
    }
    item.publish(db, req)?;
    result(item, create)
}

fn plan(
    scope: Scope,
    items: Entries,
    mut req: Call,
    kind: &str,
    id: Option<String>,
) -> Result<(Call, Change)> {
    let create = req.operation.starts_with("create");
    let delete = req.operation.starts_with("delete");
    let current = if create {
        None
    } else {
        Some(existing(&items, id.as_deref(), &req)?)
    };
    if current.is_some_and(|item| item.value["source"]["writable"] != true) {
        return Err(forbidden());
    }
    if kind == "mcp" {
        let old = current.cloned();
        return mcp::prepare(scope, items, req, old);
    }
    let declaration = if delete {
        None
    } else {
        Some(definition(kind, req.body["definition"].clone())?)
    };
    let name = match &declaration {
        Some(item) => field(item, "name")?,
        None => &current.ok_or_else(Error::missing)?.name,
    };
    if current.is_some_and(|old| old.name != name) {
        return Err(invalid("Create a new resource to change its name."));
    }
    let layer = managed(scope.id.as_deref());
    let path = if let Some(current) = current {
        current.relative_path.clone().ok_or_else(forbidden)?
    } else if kind == "agent" {
        scope.file(&format!(
            "agents/{}.yaml",
            agents::identity(name, layer, scope.id.as_deref())?
        ))
    } else {
        scope.file(&format!("skills/{name}/SKILL.md"))
    };
    let previous = scope.read(&path)?;
    if create && previous.is_some()
        || current.is_some_and(|item| item.digest() != files::hash(previous.as_deref()))
    {
        return Err(conflict());
    }
    let bytes = match &declaration {
        None => None,
        Some(value) if kind == "agent" => Some(super::super::encode_yaml(value)?),
        Some(value) => Some(skills::encode(value)?),
    };
    let source = Source {
        scope: Some(&scope),
        layer,
        path: Some(path.clone()),
        digest: files::hash(bytes.as_deref()),
    };
    let mut entry = if let Some(value) = declaration {
        if kind == "agent" {
            agents::build(source, value)?
        } else {
            let directory = path.strip_suffix("/SKILL.md").ok_or_else(conflict)?;
            let assets = scope.assets(directory, &mut 10000)?;
            if create && !assets.is_empty() {
                return Err(conflict());
            }
            skills::build(source, value, assets)?
        }
    } else {
        current.ok_or_else(Error::missing)?.clone()
    };
    preserve_skill_identity(&mut entry, &items)?;
    if let Some(current) = current
        && current.id() != entry.id()
    {
        return Err(conflict());
    }
    let prior = items.get(entry.id());
    if create && prior.is_some_and(|v| !v.deleted) {
        return Err(conflict());
    }
    entry.enabled = if create {
        Some(enabled(&req)?.unwrap_or(true))
    } else {
        enabled(&req)?
    };
    entry.deleted = delete;
    if !entry.prepare(prior, &req.now)? {
        // Explicitly writing an identical definition is still an optimistic versioned mutation.
        entry.value["version"] = json!(entry.version().checked_add(1).ok_or_else(conflict)?);
        entry.value["updated_at"] = json!(req.now);
    }
    let mut write = Change::from_bytes(scope, path, previous, bytes)?;
    if delete && kind == "skill" {
        write = write.archive_skill(serde_json::from_value(
            entry.value["resource_paths"].clone(),
        )?)?;
    }
    req.prepared = json!({"resource":entry});
    Ok((req, write))
}

pub(super) async fn write(
    store: &Store,
    req: Call,
    key: Option<RequestKey>,
    kind: &'static str,
    id: Option<String>,
    owner: Option<String>,
) -> Result<Reply> {
    match req.operation.as_str() {
        "createMcpServer" => {
            if key.is_none() {
                return Err(Error::invalid("An Idempotency-Key is required."));
            }
            validation::check("McpServerCreate", &req.body)?;
        }
        "patchMcpServer" => validation::check("McpServerPatch", &req.body)?,
        "deleteMcpServer" => (),
        "createAgent" | "createSkill" => {
            if key.is_none() {
                return Err(Error::invalid("An Idempotency-Key is required."));
            }
            validation::check(
                if kind == "agent" {
                    "AgentCreate"
                } else {
                    "SkillCreate"
                },
                &req.body,
            )?;
        }
        "patchAgent" | "patchSkill" => validation::check(
            if kind == "agent" {
                "AgentPatch"
            } else {
                "SkillPatch"
            },
            &req.body,
        )?,
        "deleteAgent" | "deleteSkill" => (),
        _ => return Err(Error::missing()),
    }
    let root = store.directory().to_owned();
    if let Some(lookup) = id.clone() {
        let plugin=store.read(move|db|Ok(db.prepare_cached(
            "SELECT 1 FROM zeek_config_resources WHERE id=? AND kind=? AND layer='plugin' AND deleted=0"
        )?.exists(params![lookup,kind])?)).await?;
        if plugin {
            return store
                .write(move |db| {
                    Scope::load(db, &root, owner.as_deref(), true)?;
                    let rows = catalog::load(db, kind, owner.as_deref())?;
                    let row = existing(&rows, id.as_deref(), &req)?;
                    installations::change_component(db, &req, row)
                })
                .await;
        }
    }
    if kind != "mcp" && req.operation.starts_with("patch") && req.body.get("definition").is_none() {
        return store
            .write(move |db| {
                Scope::load(db, &root, owner.as_deref(), true)?;
                let rows = catalog::load(db, kind, owner.as_deref())?;
                let old = existing(&rows, id.as_deref(), &req)?;
                let mut item = old.clone();
                item.enabled =
                    Some(enabled(&req)?.ok_or_else(|| invalid("Specify an enabled flag."))?);
                if item.prepare(Some(old), &req.now)? {
                    item.publish(db, &req)?;
                }
                result(item, false)
            })
            .await;
    }
    let removing = req
        .operation
        .starts_with("delete")
        .then(|| id.clone())
        .flatten();
    let (mut scope, items) = store
        .read(move |db| {
            let source = Scope::load(db, &root, owner.as_deref(), true)?;
            let prior = catalog::load(db, kind, owner.as_deref())?;
            if let Some(id) = removing {
                require_unused(db, prior.get(&id).ok_or_else(Error::missing)?)?;
            }
            Ok((source, prior))
        })
        .await?;
    let (req, change) = tokio::task::spawn_blocking(move || {
        scope.pin_identity()?;
        plan(scope, items, req, kind, id)
    })
    .await
    .map_err(|_| Error::unavailable())??;
    journal::commit(store, req, key, vec![change]).await
}
