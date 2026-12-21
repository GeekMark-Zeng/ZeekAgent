//! Authenticated, versioned debugger actions. A replacement is a new retained
//! branch. Earlier snapshots remain available for comparison and recovery.
use super::*;
use run::Current;

struct Target {
    id: String,
    version: String,
    workspace: Option<String>,
    generation: i64,
    revision: i64,
    state: Value,
    points: Value,
    preference: i64,
    snapshot: Value,
}

fn target(db: &Connection, req: &Call, write: bool) -> Result<Target> {
    let id = parameter(req, "run_id")?;
    visible_run(db, id)?;
    let mut stmt=db.prepare_cached(
        "SELECT w.version_id,w.generation,w.revision,w.control_json,w.breakpoints_json,
          w.breakpoint_version,r.snapshot_json,r.session_id,s.workspace_id
         FROM zeek_workflow_runs w JOIN zeek_runs r ON r.id=w.run_id AND r.generation=w.generation
         JOIN zeek_sessions s ON s.id=r.session_id JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
         WHERE w.run_id=? AND json_extract(r.snapshot_json,'$.workflow_version_id')=w.version_id
           AND json_extract(c.snapshot_json,'$.workflow.version_id')=w.version_id"
    )?;
    let mut result = stmt.query([id])?;
    let row = result.next()?.ok_or_else(Error::missing)?;
    let session: String = row.get(7)?;
    conversations::require_session(db, &session, write)?;
    Ok(Target {
        id: id.into(),
        version: row.get(0)?,
        workspace: row.get(8)?,
        generation: row.get(1)?,
        revision: row.get(2)?,
        state: serde_json::from_str(&row.get::<_, String>(3)?)?,
        points: serde_json::from_str(&row.get::<_, String>(4)?)?,
        preference: row.get(5)?,
        snapshot: serde_json::from_str(&row.get::<_, String>(6)?)?,
    })
}

fn sensitive(name: &str) -> bool {
    let normalized = name.to_ascii_lowercase().replace(['-', '_', ' '], "");
    [
        "secret",
        "apikey",
        "accesstoken",
        "authorization",
        "password",
        "privatekey",
        "credential",
        "refreshtoken",
        "cookie",
        "bearer",
        "authtoken",
        "token",
    ]
    .iter()
    .any(|k| normalized.contains(k))
}

fn redacted(value: &mut Value) {
    match value {
        Value::Object(map) => {
            for (name, item) in map {
                if sensitive(name) {
                    *item = json!("[redacted]");
                } else {
                    redacted(item);
                }
            }
        }
        Value::Array(items) => {
            for item in items {
                redacted(item)
            }
        }
        _ => {}
    }
}

fn context(
    db: &Connection,
    selected: &Target,
    checkpoint: &Value,
    path: &[String],
) -> Result<Value> {
    let state = &checkpoint["state"]["workflow"];
    let stack = state["stack"].as_array().ok_or_else(conflict)?;
    let row = stack
        .iter()
        .find(|frame| frame["path"] == json!(path))
        .ok_or_else(Error::missing)?;
    let version = field(row, "version_id")?;
    let raw:String=db.prepare_cached(
        "SELECT v.snapshot_json FROM zeek_workflow_versions v JOIN zeek_workflows w ON v.workflow_id=w.id
          WHERE v.id=? AND w.owner IN ('',?)"
    )?.query_row(params![version,selected.workspace],|r|r.get(0)).optional()?.ok_or_else(Error::missing)?;
    let frozen: Value = serde_json::from_str(&raw)?;
    let graph = compile(&frozen["document"])?;
    let machine = graph
        .restore(&row["machine"], field(row, "digest")?)
        .map_err(convert)?;
    let mut values = machine.values();
    redacted(&mut values);
    let editable = selected.snapshot["status"] == "paused"
        && selected.snapshot["checkpoint_ref"] == checkpoint["reference"]
        && stack.last() == Some(row)
        && state["waiting"].is_null()
        && state["pending"].is_null()
        && state["receipt"].is_null();
    let fields = if editable {
        graph
            .editable_fields()
            .into_iter()
            .filter(|key| !sensitive(key))
            .collect::<Vec<String>>()
    } else {
        vec![]
    };
    let mut actions = vec!["state", "node_breakpoints"];
    if editable {
        actions.extend(["step", "update"])
    }
    Ok(
        json!({"checkpoint_ref":checkpoint["reference"],"superstep":state["step"],
        "next_nodes":machine.ready().collect::<Vec<_>>(),"values":values,
        "editable_fields":fields,"debug_capabilities":actions}),
    )
}

pub(super) fn read(db: &Connection, req: &Call) -> Result<Reply> {
    let selected = target(db, req, false)?;
    if req.operation == "getBreakpoints" {
        return versioned(json!({"version":selected.preference,"breakpoints":selected.points}));
    }
    let checkpoint = execution::read_debug_checkpoint(
        db,
        &selected.id,
        req.query.get("checkpoint_id").map(String::as_str),
    )?;
    let path = req
        .query
        .get("graph_path")
        .into_iter()
        .flat_map(|s| s.split('/'))
        .filter(|s| !s.is_empty())
        .map(String::from)
        .collect::<Vec<_>>();
    Ok(Reply::json(
        200,
        context(db, &selected, &checkpoint, &path)?,
    ))
}

fn points(db: &Connection, req: &Call, selected: &Target) -> Result<Reply> {
    if req.version != Some(selected.preference) {
        return Err(stale());
    }
    ensure_fields(&req.body, &["breakpoints"])?;
    let points = req.body["breakpoints"]
        .as_array()
        .filter(|list| list.len() <= 1000)
        .ok_or_else(invalid)?;
    let mut unique = BTreeSet::new();
    for item in points {
        ensure_fields(item, &["graph_path", "node_id", "when"])?;
        let path = item["graph_path"]
            .as_array()
            .filter(|v| v.len() <= 64)
            .ok_or_else(invalid)?;
        let mut version = selected.version.clone();
        for parent in path {
            let (_, bindings) =
                dependencies::verified(db, selected.workspace.as_deref(), &version)?;
            let key = parent.as_str().ok_or_else(invalid)?;
            version = field(&bindings["bindings"][key], "version_id")?.to_owned();
        }
        let (graph, _) = dependencies::verified(db, selected.workspace.as_deref(), &version)?;
        if graph.node_input(field(item, "node_id")?).is_none()
            || !matches!(field(item, "when")?, "before" | "after")
            || !unique.insert(digest(item))
        {
            return Err(invalid());
        }
    }
    if db.execute(
        "UPDATE zeek_workflow_runs SET breakpoints_json=?,breakpoint_version=breakpoint_version+1
        WHERE run_id=? AND generation=? AND breakpoint_version=?",
        params![
            req.body["breakpoints"].to_string(),
            selected.id,
            selected.generation,
            selected.preference
        ],
    )? != 1
    {
        return Err(stale());
    }
    versioned(json!({"version":selected.preference+1,"breakpoints":points}))
}

fn edit(db: &Connection, req: &Call, selected: &Target) -> Result<Reply> {
    let mut current = Current::restore(
        db,
        selected.workspace.as_deref(),
        selected.revision,
        selected.state.clone(),
        selected.points.clone(),
    )?;
    if !current.state["receipt"].is_null()
        || !current.state["waiting"].is_null()
        || !current.state["pending"].is_null()
    {
        return Err(conflict());
    }
    current.machine = match field(&req.body, "mode")? {
        "update" => {
            let values = &req.body["values"];
            if values
                .as_object()
                .is_none_or(|m| m.keys().any(|k| sensitive(k)))
            {
                return Err(invalid());
            }
            current
                .graph
                .update(&current.machine, values)
                .map_err(|_| invalid())?
        }
        "skip" => current
            .graph
            .skip(
                &current.machine,
                field(&req.body, "node_id")?,
                req.body
                    .get("replacement_output")
                    .ok_or_else(invalid)?
                    .clone(),
            )
            .map_err(convert)?,
        _ => return Err(invalid()),
    };
    let payload = current.encode()?;
    let updated = execution::replace_debug_checkpoint(
        db,
        req,
        &selected.id,
        selected.generation,
        &req.body["checkpoint_ref"],
        payload,
    )?;
    current.persist(db, &selected.id, selected.generation)?;
    db.execute("INSERT INTO zeek_workflow_edits(run_id,generation,reference,revision,request_digest,state_json)
        VALUES(?,?,?,?,?,?)",params![selected.id,selected.generation,
           field(&updated["reference"],"checkpoint_id")?,current.revision,digest(&req.body),
           current.state.to_string()])?;
    let after = target(db, req, true)?;
    Ok(Reply::json(
        200,
        context(
            db,
            &after,
            &updated,
            &serde_json::from_value::<Vec<String>>(current.path)?,
        )?,
    ))
}

pub(super) fn change(db: &Connection, req: &Call) -> Result<Reply> {
    let selected = target(db, req, true)?;
    if req.version.is_none() {
        return Err(Error::new(
            428,
            "version_required",
            "An If-Match version is required.",
        ));
    }
    if req.operation == "setBreakpoints" {
        return points(db, req, &selected);
    }
    if req.version != selected.snapshot["version"].as_i64()
        || req.body["expected_version"] != selected.snapshot["version"]
        || req.body["expected_generation"] != selected.generation
    {
        return Err(stale());
    }
    if req.body["checkpoint_ref"] != selected.snapshot["checkpoint_ref"]
        || selected.snapshot["status"] != "paused"
        || req.body["checkpoint_ref"].is_null()
    {
        return Err(conflict());
    }
    let record = execution::read_debug_checkpoint(db, &selected.id, None)?;
    if record["state"]["workflow"] != selected.state {
        return Err(conflict());
    }
    if req.operation == "updateDebugState" {
        return edit(db, req, &selected);
    }
    ensure_fields(
        &req.body,
        &["expected_version", "expected_generation", "checkpoint_ref"],
    )?;
    let mut resume = Call::new("resumeRun");
    resume.body = req.body.clone();
    resume.path = req.path.clone();
    resume.epoch = req.epoch.clone();
    resume.version = req.version;
    resume.now = req.now.clone();
    resume.body["action"] = json!("continue");
    let reply = execution::handle(db, &resume)?;
    if db.execute(
        "UPDATE zeek_workflow_runs SET single_step=1 WHERE run_id=? AND generation=?
         AND revision=? AND single_step=0",
        params![selected.id, selected.generation, selected.revision],
    )? != 1
    {
        return Err(stale());
    }
    Ok(reply)
}
