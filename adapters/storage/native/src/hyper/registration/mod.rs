//! An explicit directory instruction belongs to the user, never to the
//! planner. Pin it before writing. Re-read the same authority at dispatch,
//! before any mutation and before publishing a new workspace identity.
use super::*;
use std::path::Path;
use zeekagent_coordination::registration::{self as policy, Directory};
mod host;
mod project;
mod worker;
pub(super) use project::{attach, candidate};
pub(crate) use worker::execute;

fn refuse(reason: &str, status: u16) -> Error {
    Error::new(
        status,
        if status == 403 {
            "permission_denied"
        } else if status == 409 {
            "dependency_conflict"
        } else {
            "invalid_request"
        },
        match reason {
            "directory_missing" => {
                "The directory does not exist. Name the exact folder if you want to create it."
            }
            "directory_creation_not_authorized" => {
                "The original request did not authorize creating this directory."
            }
            "service_storage" => "Studio data or application files cannot be a workspace.",
            "not_directory" => "The selected path is not a directory.",
            "directory_changed" => "The selected directory changed before registration.",
            _ => "Use a local directory explicitly designated by the current user instruction.",
        },
    )
    .details(json!({"reason":reason}))
}

fn validate(text: &str, spec: &Value) -> Result<()> {
    if !spec["create_directory"].is_boolean()
        || !spec["base_path"].is_null() && !spec["base_path"].is_string()
    {
        return Err(invalid("invalid_root"));
    }
    policy::authorize(
        text,
        field(spec, "root_path")?,
        spec["base_path"].as_str(),
        spec["create_directory"] == true,
    )
    .map_err(|reason| refuse(reason, if reason == "invalid_root" { 422 } else { 403 }))?;
    host::requested(spec)?;
    Ok(())
}

fn spec(d: &Directory) -> Value {
    json!({"root_path":d.root,"base_path":d.base,"create_directory":d.create})
}

fn source(db: &Connection, epoch: &str, id: &str, spec: &Value) -> Result<Value> {
    let (raw,text):(String,String)=db.prepare_cached(
        "SELECT json_object('objective_id',i.objective_id,'input_revision',i.input_revision,
                'control_epoch',g.control_epoch,'activation',h.version,'source_input_id',i.id,'epoch',?2),i.text
          FROM zeek_hyper_inputs i JOIN zeek_hyper_objectives g ON g.id=i.objective_id
          JOIN zeek_hyper_conversations c ON c.id=g.conversation_id AND c.deleted_at IS NULL
          JOIN zeek_hyper_config h ON h.id=1 AND h.enabled
          WHERE i.id=?1 AND i.issuer_kind='user' AND json_extract(i.request_json,'$.database_epoch')=?2
            AND g.intent='active' AND g.closure='open' AND g.review_required=0
            AND json_extract(i.request_json,'$.directory_control')=g.control_epoch
            AND (g.input_revision=i.input_revision OR
                (g.input_revision<i.input_revision AND json_extract(i.delivery_json,'$.delivery_state')='workspace_registration'))")?
        .query_row([id,epoch],|r|Ok((r.get(0)?,r.get(1)?))).optional()?.ok_or_else(||conflict("source_changed"))?;
    validate(&text, spec)?;
    Ok(serde_json::from_str(&raw)?)
}

/// Called by the HTTP preflight on the read pool, after idempotency replay.
pub fn prepare(db: &Connection, req: &mut Call, profile: &Path) -> Result<()> {
    check_epoch(req)?;
    if req.operation == "ensureHyperWorkspace" {
        let mut request = copy(&req.body, &["root_path", "base_path", "create_directory"]);
        if request.get("create_directory").is_none() {
            request["create_directory"] = json!(false)
        }
        if request.get("base_path").is_none() {
            request["base_path"] = Value::Null
        }
        let input = field(&req.body, "source_input_id")?;
        let facts = source(db, &req.epoch, input, &request)?;
        let observed = host::observe(db, &request, profile)?;
        req.prepared = json!({"binding":observed,"request":request,"scope":facts});
        return Ok(());
    }
    if !config::enabled(db)? {
        return Ok(());
    }
    let text = field(&req.body, "text")?;
    let Some(command) = policy::instruction(text).or_else(|| policy::placement(text)) else {
        return Ok(());
    };
    let request = spec(&command);
    if !command.standalone && validate(text, &request).is_err() {
        return Ok(());
    }
    let prepared = validate(text, &request).and_then(|_| host::observe(db, &request, profile));
    let value = match prepared {
        Ok(binding) => json!({"request":request,"binding":binding}),
        Err(e) if e.status < 500 => json!({"request":request,"refusal":failure(&request,&e)}),
        Err(e) => return Err(e),
    };
    req.prepared = json!({"registration":value,"directory_only":command.standalone});
    Ok(())
}

fn failure(spec: &Value, e: &Error) -> Value {
    let root = host::requested(spec)
        .ok()
        .map(|p| json!(p))
        .unwrap_or_else(|| spec["root_path"].clone());
    json!({"status":"failed","root_path":root,"reason":e.details["reason"].as_str().unwrap_or(&e.code),
        "message":e.message})
}

fn queue(db: &Connection, req: &Call, data: &Value) -> Result<Value> {
    let input = field(&data["scope"], "source_input_id")?;
    if source(db, &req.epoch, input, &data["request"])? != data["scope"] {
        return Err(conflict("source_changed"));
    }
    let mut stmt=db.prepare_cached("SELECT id,payload_json FROM zeek_jobs
        WHERE kind='workspace_registration' AND json_extract(payload_json,'$.scope.source_input_id')=?
        ORDER BY ordinal DESC")?;
    let mut prior = stmt.query([input])?;
    while let Some(row) = prior.next()? {
        let saved: Value = serde_json::from_str(&row.get::<_, String>(1)?)?;
        if saved["request"] == data["request"] {
            let id: String = row.get(0)?;
            return Ok(
                json!({"job_id":id,"status":"queued","operation_id":null,"links":{"job":format!("/api/v1/jobs/{id}")}}),
            );
        }
        if saved["binding"]["path"] == data["binding"]["path"] {
            return Err(conflict("directory_request_changed"));
        }
    }
    execution::enqueue_job(
        db,
        req,
        "workspace_registration",
        data.clone(),
        "restart",
        None,
    )
}

pub(super) fn ensure(db: &Connection, req: &Call) -> Result<Reply> {
    let prepared = &req.prepared;
    if prepared["scope"]["source_input_id"] != req.body["source_input_id"]
        || prepared["request"]["root_path"] != req.body["root_path"]
    {
        return Err(denied());
    }
    Ok(Reply::json(202, queue(db, req, prepared)?))
}

pub(super) fn direct(db: &Connection, req: &Call, input: &str, data: &Value) -> Result<()> {
    if data["refusal"].is_object() {
        db.execute(
            "UPDATE zeek_hyper_inputs SET delivery_json=json_set(delivery_json,
          '$.workspace_registrations',json_array(json(?))) WHERE id=?",
            [&data["refusal"].to_string(), input],
        )?;
    } else {
        let mut prepared = data.clone();
        prepared["scope"] = source(db, &req.epoch, input, &data["request"])?;
        queue(db, req, &prepared)?;
    }
    Ok(())
}

pub(super) fn status(db: &Connection, item: &mut Value) -> Result<()> {
    let state: Option<String> = db
        .prepare_cached(
            "SELECT coalesce(json_extract(delivery_json,'$.workspace_registrations[0].outcome'),
                         json_extract(delivery_json,'$.workspace_registrations[0].status'))
          FROM zeek_hyper_inputs WHERE objective_id=? AND input_revision=?
          AND json_extract(delivery_json,'$.delivery_state')='workspace_registration'",
        )?
        .query_row(
            params![item["id"].as_str(), item["input_revision"].as_i64()],
            |r| r.get(0),
        )
        .optional()?
        .flatten();
    if let Some(status) = state {
        item["directory_status"] = json!(status)
    }
    Ok(())
}

pub(crate) fn sync(db: &Connection, req: &Call, snapshot: &Value, payload: &Value) -> Result<()> {
    let input = field(&payload["scope"], "source_input_id")?;
    let goal = field(&payload["scope"], "objective_id")?;
    let mut entry = copy(&snapshot["result"], &["outcome", "workspace_id"]);
    entry["status"] = snapshot["status"].clone();
    entry["job_id"] = snapshot["id"].clone();
    entry["root_path"] = payload["binding"]["path"].clone();
    if let Some(reason) = snapshot["diagnostics"][0]["code"].as_str() {
        entry["reason"] = json!(reason);
        entry["message"] = snapshot["diagnostics"][0]["message"].clone();
    }
    let raw: String = db.query_row(
        "SELECT delivery_json FROM zeek_hyper_inputs WHERE id=? AND objective_id=?",
        [input, goal],
        |r| r.get(0),
    )?;
    let mut delivery: Value = serde_json::from_str(&raw)?;
    if delivery.get("workspace_registrations").is_none() {
        delivery["workspace_registrations"] = json!([])
    }
    let receipts = delivery["workspace_registrations"]
        .as_array_mut()
        .ok_or_else(Error::unavailable)?;
    if let Some(previous) = receipts.iter_mut().find(|v| v["job_id"] == entry["job_id"]) {
        *previous = entry
    } else {
        receipts.push(entry)
    }
    db.execute(
        "UPDATE zeek_hyper_inputs SET delivery_json=? WHERE id=?",
        [&delivery.to_string(), input],
    )?;
    event(
        db,
        req,
        "hyper.input.changed",
        json!({"objective_id":goal,"input_id":input,
        "input_revision":payload["scope"]["input_revision"]}),
    )?;
    let version = objectives::changed(db, req, goal)?;
    if matches!(
        snapshot["status"].as_str(),
        Some("succeeded" | "failed" | "cancelled" | "recovery_required")
    ) && let Ok(chat) = visible(db, goal)
    {
        conversations::activity(db, req, &chat, Some(goal), input, version)?;
    }
    Ok(())
}

pub(super) fn conversation(
    db: &Connection,
    req: &Call,
    chat: &str,
    body: &Value,
    receipt: &Value,
) -> Result<Reply> {
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_hyper_turns WHERE conversation_id=? AND status='pending'",
        )?
        .exists([chat])?
    {
        return Err(conflict("conversation_busy"));
    }
    let turn = new_id("chat");
    db.execute("INSERT INTO zeek_hyper_turns(id,conversation_id,objective_id,status,requested_at,
        responded_at,request_json,response_json,revision) VALUES(?1,?2,?3,'delegated',?4,?4,?5,?6,1)",
        params![turn,chat,field(receipt,"objective_id")?,req.now,body.to_string(),
            json!({"input_id":receipt["input_id"]}).to_string()])?;
    Ok(Reply::json(
        202,
        json!({"turn_id":turn,"conversation_id":chat}),
    ))
}

pub(crate) use worker::published;

#[cfg(all(test, windows))]
mod tests;
