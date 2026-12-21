//! Built-in slash commands use the same typed services and replay key as
//! ordinary requests. The command catalog never executes a model.
use super::*;

const SESSION: &[&str] = &["model", "tree", "fork", "export", "clear", "goal"];

pub fn commands_catalog(active: bool) -> Vec<Value> {
    let string = json!({"type":"string","minLength":1});
    let flag = json!({"type":"boolean"});
    let positive = json!({"type":"integer","minimum":1});
    [
        ("model","Select the model for subsequent turns.",json!({"model_ref":string}),vec!["model_ref"]),
        ("tree","Read the session tree.",json!({}),vec![]),
        ("fork","Preview an isolated fork of a saved message.",json!({"message_id":string}),vec![]),
        ("export","Export a frozen copy of this conversation.",json!({
           "format":{"enum":["html","markdown","json"],"default":"markdown"},
           "include_subagent_details":flag,"include_artifacts":flag,"include_images":flag}),vec![]),
        ("clear","Clear future context and retain the message history.",json!({}),vec![]),
        ("help","Show built-in command help.",json!({"command":string}),vec![]),
        ("agents","List available agents.",json!({}),vec![]),
        ("skills","List available skills.",json!({}),vec![]),
        ("mcp","List configured MCP servers without connecting.",json!({}),vec![]),
        ("permissions","Inspect the current permission ceilings and grants.",json!({}),vec![]),
        ("goal","Inspect or change the current task's verification policy.",json!({
            "action":{"enum":["on","off","status"],"default":"status"},"development_id":string,
            "run_id":string,"expected_generation":positive,"expected_policy_revision":{"type":"integer","minimum":0}
        }),vec!["development_id"])
    ].into_iter().map(|(name,description,properties,required)|json!({
        "name":name,"description":description,"available":active||!SESSION.contains(&name),
        "argument_schema":{"type":"object","properties":properties,"additionalProperties":false,"required":required}
    })).collect()
}

fn bad_request() -> Error {
    Error::new(422, "invalid_request", "Invalid command or arguments.")
}

fn validate(body: &Value) -> Result<&str> {
    use std::sync::OnceLock;
    static VALIDATORS: OnceLock<Vec<(String, jsonschema::Validator)>> = OnceLock::new();
    ensure_fields(body, &["name", "args", "session_id", "expected_version"])
        .map_err(|_| bad_request())?;
    let name = field(body, "name").map_err(|_| bad_request())?;
    let validators = VALIDATORS.get_or_init(|| {
        commands_catalog(true)
            .into_iter()
            .map(|command| {
                let valid = jsonschema::validator_for(&command["argument_schema"])
                    .expect("Static built-in command schema");
                (command["name"].as_str().unwrap().into(), valid)
            })
            .collect()
    });
    if !validators
        .iter()
        .any(|(item, validator)| item == name && validator.is_valid(&body["args"]))
    {
        return Err(bad_request());
    }
    if SESSION.contains(&name) || !body["session_id"].is_null() {
        field(body, "session_id").map_err(|_| bad_request())?;
    }
    if (matches!(name, "model" | "clear") || body.get("expected_version").is_some())
        && body["expected_version"].as_i64().unwrap_or(0) <= 0
    {
        return Err(bad_request());
    }
    if name == "goal" && matches!(body["args"]["action"].as_str(), Some("on" | "off")) {
        for key in ["run_id", "expected_generation", "expected_policy_revision"] {
            if body["args"][key].is_null() {
                return Err(bad_request());
            }
        }
    }
    Ok(name)
}

/// A command may not republish a catalog fetched for another binding.
fn binding(db: &Connection, id: Option<&str>) -> Result<Value> {
    let Some(id) = id else { return Ok(Value::Null) };
    conversations::require_session(db, id, false)?;
    db.query_row("SELECT workspace_id,archived_at IS NULL,permission_revision,
        permission_level,execution_mode FROM zeek_sessions WHERE id=?",[id],|r|Ok(json!({
        "session":id,"workspace":r.get::<_,Option<String>>(0)?,"active":r.get::<_,bool>(1)?,
        "revision":r.get::<_,u64>(2)?,"level":r.get::<_,String>(3)?,"mode":r.get::<_,String>(4)?
    }))).map_err(Into::into)
}
fn list(db: &Connection, req: &Call) -> Result<Reply> {
    let view = binding(db, req.query.get("session_id").map(String::as_str))?;
    let entries = commands_catalog(view["active"] == true);
    let page = Page::start(db, req, view)?;
    let start = usize::try_from(page.ordinal()?).map_err(|_| bad_request())?;
    let end = start.saturating_add(page.limit()).min(entries.len());
    let items = entries.get(start..end).ok_or_else(bad_request)?.to_vec();
    page.finish(
        db,
        items,
        (end < entries.len()).then(|| (end.to_string(), String::new())),
    )
}

fn permissions(db: &Connection, view: &Value) -> Result<Value> {
    let mut query = db.prepare_cached(
        "SELECT snapshot_json FROM zeek_grants WHERE scope='user'
            OR (scope='workspace' AND scope_id=?) OR (scope='session' AND scope_id=?) ORDER BY id",
    )?;
    let mut rows = query.query(params![
        view["workspace"].as_str(),
        view["session"].as_str()
    ])?;
    let mut grants = vec![];
    while let Some(row) = rows.next()? {
        let grant: Value = serde_json::from_str(&row.get::<_, String>(0)?)?;
        if !(grant["scope"] == "user"
            || (grant["scope"] == "workspace"
                && !view["workspace"].is_null()
                && grant["scope_id"] == view["workspace"])
            || (grant["scope"] == "session"
                && !view["session"].is_null()
                && grant["scope_id"] == view["session"]))
        {
            return Err(conflict());
        }
        grants.push(grant)
    }
    let level = view["level"].as_str().unwrap_or("workspace_full");
    Ok(
        json!({"configured_ceilings":{"session":{"automatic_level":level,
        "max_level":if level=="workspace_full"{"full"}else{level},"allowed_tools":null},"agent":null,"parent":null},
        "session_permission_level":view["level"],"authority":if view.is_null(){"default"}else{"session"},
        "grants":grants,"execution_mode":view["mode"]}),
    )
}

fn prepare_child(db: &Connection, req: &mut Call) -> Result<()> {
    let body = &req.body;
    let id = body["session_id"].as_str();
    let view = binding(db, id)?;
    if view != req.prepared["binding"] {
        return Err(conflict());
    }
    let name = field(body, "name")?;
    if !SESSION.contains(&name) || name == "goal" {
        return Ok(());
    }
    let session = id.ok_or_else(bad_request)?;
    conversations::require_session(db, session, true)?;
    let args = &body["args"];
    let (op, payload) = match name {
        "model" => ("patchSession", json!({"model_ref":args["model_ref"]})),
        "fork" => {
            let (message,version):(String,i64)=db.prepare_cached(
                "SELECT link.message_id,coalesce(link.frozen_version,m.version) FROM zeek_session_messages link
                JOIN zeek_messages m ON link.message_id=m.id WHERE link.session_id=?1
                  AND (?2 IS NULL OR link.message_id=?2) ORDER BY link.ordinal DESC LIMIT 1"
            )?.query_row(params![session,args["message_id"].as_str()],|r|Ok((r.get(0)?,r.get(1)?)))
                .optional()?.ok_or_else(Error::missing)?;
            (
                "previewFork",
                json!({"message_id":message,"expected_message_version":version}),
            )
        }
        "export" => {
            let mut data = args.clone();
            if data.get("format").is_none() {
                data["format"] = json!("markdown")
            }
            ("exportSession", data)
        }
        "tree" => ("getSessionTree", Value::Null),
        "clear" => (
            "clearContext",
            json!({"expected_context_version":body["expected_version"]}),
        ),
        _ => return Err(bad_request()),
    };
    let mut inner = target(req, op, session, payload);
    conversations::prepare(db, &mut inner)?;
    req.prepared["child"] = json!({"operation":op,"payload":inner.body,"prepared":inner.prepared});
    Ok(())
}

fn target(req: &Call, op: &str, session: &str, payload: Value) -> Call {
    let mut inner = Call::new(op);
    inner.path.insert("session_id".into(), session.into());
    inner.epoch = req.epoch.clone();
    inner.now = req.now.clone();
    inner.version = req.body["expected_version"].as_i64();
    inner.body = payload;
    inner
}
fn result(kind: &str, data: Value, url: &str) -> Result<Reply> {
    Ok(Reply::json(
        200,
        json!({"kind":kind,"data":data,"resource_url":url}),
    ))
}

fn execute(db: &Connection, req: &Call) -> Result<Reply> {
    let body = &req.body;
    let args = &body["args"];
    let name = field(body, "name")?;
    let id = body["session_id"].as_str();
    let view = binding(db, id)?;
    if view != req.prepared["binding"] {
        return Err(conflict());
    }
    if SESSION.contains(&name) {
        conversations::require_session(db, id.ok_or_else(bad_request)?, true)?
    }
    match name {
        "help" => {
            let mut all = commands_catalog(view["active"] == true);
            if let Some(selected) = args["command"].as_str() {
                all.retain(|row| row["name"] == selected);
                if all.is_empty() {
                    return Err(Error::missing());
                }
            }
            result("data", json!({"commands":all}), "/api/v1/commands")
        }
        "agents" | "skills" | "mcp" => result(
            "data",
            req.prepared["catalog"].clone(),
            &format!("/api/v1/catalogs/{name}"),
        ),
        "permissions" => result("data", permissions(db, &view)?, "/api/v1/grants"),
        "goal" => {
            let session = id.ok_or_else(bad_request)?;
            let data = crate::verification::goal_command(db, req, session, args)?;
            result(
                "data",
                data,
                &format!("/api/v1/sessions/{session}/developments"),
            )
        }
        _ => {
            let session = id.ok_or_else(bad_request)?;
            let child = &req.prepared["child"];
            let mut inner = target(
                req,
                field(child, "operation")?,
                session,
                child["payload"].clone(),
            );
            inner.prepared = child["prepared"].clone();
            let data = if name == "clear" {
                crate::context::clear(db, &inner)?
            } else {
                conversations::handle(db, &inner)?
            }
            .body;
            let url = format!("/api/v1/sessions/{session}");
            match name {
                "tree" => result("data", data, &format!("{url}/tree")),
                "model" => result(
                    "data",
                    json!({"session":data,"effective_at":"next_turn"}),
                    &url,
                ),
                "fork" => result("preview", data, &format!("{url}/forks")),
                "clear" => result("data", data, &format!("{url}/context")),
                "export" => {
                    let link = format!("/api/v1/jobs/{}", field(&data, "job_id")?);
                    result("job", data, &link)
                }
                _ => Err(bad_request()),
            }
        }
    }
}

pub(super) async fn dispatch(
    store: &Store,
    mut req: Call,
    key: Option<RequestKey>,
) -> Result<Reply> {
    if req.operation == "listCommands" {
        return store.read(move |db| list(db, &req)).await;
    }
    let key = key.ok_or_else(bad_request)?;
    let name = validate(&req.body)?;
    let session = req.body["session_id"].as_str().map(str::to_owned);
    let id = session.clone();
    let view = store.read(move |db| binding(db, id.as_deref())).await?;
    req.prepared = json!({"binding":view});
    if matches!(name, "agents" | "skills" | "mcp") {
        let mut catalog = Call::new("getCatalog");
        catalog.epoch = req.epoch.clone();
        catalog.path.insert("kind".into(), name.into());
        catalog.query.insert("limit".into(), "200".into());
        if let Some(id) = session {
            catalog.query.insert("session_id".into(), id);
        }
        req.prepared["catalog"] = configuration::dispatch(store, catalog, None).await?.body;
    }
    store.mutate(req, key, prepare_child, execute).await
}
