use super::*;

const SUMMARY:&str="SELECT json_object('id',g.id,'conversation_id',g.conversation_id,'created_at',g.created_at,
 'updated_at',g.updated_at,'title',g.title,'version',g.version,'input_revision',g.input_revision,
 'requirements_revision',g.requirements_revision,'control_epoch',g.control_epoch,'context_epoch',g.context_epoch,
 'intent',g.intent,'closure',g.closure,'review_required',json(iif(g.review_required,'true','false')))
 FROM zeek_hyper_objectives g JOIN zeek_hyper_conversations c ON c.id=g.conversation_id
 WHERE c.deleted_at IS NULL ";

pub(super) fn get(db: &Connection, id: &str) -> Result<Value> {
    let s: String = db
        .prepare_cached(&format!("{SUMMARY} AND g.id=?"))?
        .query_row([id], |r| r.get(0))
        .optional()?
        .ok_or_else(Error::missing)?;
    let mut item = serde_json::from_str(&s)?;
    registration::status(db, &mut item)?;
    Ok(item)
}

fn list(db: &Connection, req: &Call) -> Result<Reply> {
    let chat = query(req, "conversation_id");
    if let Some(id) = chat {
        conversations::current(db, id, false)?;
    }
    let mut select = db.prepare_cached(&format!(
        "{SUMMARY} AND (?1 IS NULL OR g.conversation_id=?1)
        ORDER BY g.updated_at DESC,g.ordinal DESC"
    ))?;
    let mut rows = select.query([chat])?;
    let mut data = vec![];
    while let Some(row) = rows.next()? {
        data.push(serde_json::from_str(&row.get::<_, String>(0)?)?);
    }
    let mut slice = page(db, req, data)?;
    for row in slice["items"].as_array_mut().into_iter().flatten() {
        registration::status(db, row)?;
    }
    for row in slice["items"]
        .as_array_mut()
        .into_iter()
        .flatten()
        .filter(|v| v["closure"] == "completed")
    {
        let goal = field(row, "id")?;
        let route: Option<String> = db
            .prepare_cached(
                "SELECT json_extract(summary_json,'$.id') FROM zeek_hyper_objectives WHERE id=?",
            )?
            .query_row([goal], |r| r.get(0))?;
        if let Some(notice) = route
            && !validity::available(db, goal, &notice)?
        {
            row["closure"] = json!("open");
        }
    }
    Ok(ok(slice))
}

pub(super) fn detail(db: &Connection, id: &str, brief: bool) -> Result<Value> {
    let mut doc = get(db, id)?;
    let (missing,tasks,planning,summary,restore):(i64,i64,Option<String>,Option<String>,Option<String>)=db.prepare_cached(
        "SELECT (SELECT count(*) FROM zeek_hyper_requirements
                WHERE objective_id=g.id AND required=1 AND state='unassigned'),
                (SELECT count(*) FROM zeek_hyper_work_items WHERE objective_id=g.id AND management_state<>'source_retired'),
                (SELECT planning_json FROM zeek_hyper_inputs WHERE objective_id=g.id AND input_revision=g.input_revision),
                g.summary_json,g.restore_id FROM zeek_hyper_objectives g WHERE g.id=?"
    )?.query_row([id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?)))?;
    doc["unassigned_required"] = json!(missing);
    doc["work_item_count"] = json!(tasks);
    if let Some(restore) = restore {
        doc["restore_id"] = json!(restore);
    }
    if let Some(s) = planning {
        let mut item: Value = serde_json::from_str(&s)?;
        if brief {
            item.as_object_mut()
                .ok_or_else(Error::unavailable)?
                .remove("plan");
        }
        doc["planning"] = item;
    }
    if let Some(raw) = summary {
        let notice: Value = serde_json::from_str(&raw)?;
        let frozen: String = db
            .prepare_cached(
                "SELECT results_json FROM zeek_hyper_deliveries
           WHERE id=? AND objective_id=? AND input_revision=? AND requirements_revision=?",
            )?
            .query_row(
                params![
                    field(&notice, "id")?,
                    id,
                    notice["input_revision"].as_i64(),
                    notice["requirements_revision"].as_i64()
                ],
                |r| r.get(0),
            )?;
        let mut outcomes: Vec<Value> = serde_json::from_str(&frozen)?;
        if validity::current(db, id, &mut outcomes)? {
            if notice["synthesis"].is_object() {
                doc["synthesis"] = notice["synthesis"].clone();
            }
            doc["completion"] = notice;
        } else {
            doc["closure"] = json!("open");
            if notice["synthesis"].is_object() {
                doc["synthesis"] = json!({"status":"blocked","reason":"report_sources_changed",
                   "requirements":notice["synthesis"]["requirements"]});
            }
        }
    } else if let Some(value) = synthesis::view(db, id)? {
        doc["synthesis"] = value;
    }
    Ok(doc)
}

pub(super) fn changed(db: &Connection, req: &Call, goal: &str) -> Result<i64> {
    let v: i64 = db.query_row(
        "UPDATE zeek_hyper_objectives SET version=version+1,updated_at=max(updated_at,?)
        WHERE id=? RETURNING version",
        params![req.now, goal],
        |r| r.get(0),
    )?;
    event(
        db,
        req,
        "hyper.objective.changed",
        json!({"objective_id":goal,"version":v}),
    )?;
    Ok(v)
}

pub(super) fn inputs(
    db: &Connection,
    id: &str,
    revision: Option<i64>,
    brief: bool,
) -> Result<Vec<Value>> {
    let mut s=db.prepare_cached("SELECT id,issuer_kind,text,input_revision,request_json,created_at,planning_json,delivery_json
        FROM zeek_hyper_inputs WHERE objective_id=? AND (?2 IS NULL OR input_revision=?2) ORDER BY input_revision DESC")?;
    let mut rows = s.query(params![id, revision])?;
    let mut result = vec![];
    while let Some(r) = rows.next()? {
        let input: Value = serde_json::from_str(&r.get::<_, String>(4)?)?;
        let mut info: Value = serde_json::from_str(&r.get::<_, String>(7)?)?;
        info["id"] = json!(r.get::<_, String>(0)?);
        info["issuer_kind"] = json!(r.get::<_, String>(1)?);
        info["text"] = json!(r.get::<_, String>(2)?);
        info["input_revision"] = json!(r.get::<_, i64>(3)?);
        info["created_at"] = json!(r.get::<_, String>(5)?);
        info["execution_settings"] = input["execution_settings"].clone();
        if info["delivery_state"] == "workspace_registration" {
            info["planning"] = Value::Null;
        }
        let source = field(&info, "id")?.to_owned();
        if let Some(items) = info.get_mut("completions").and_then(Value::as_array_mut) {
            for notice in items.iter_mut() {
                if !validity::available(db, id, field(notice, "id")?)? {
                    *notice = Value::Null;
                }
            }
            items.retain(Value::is_object);
        }
        if input["file_handoffs"].is_array() || input["legacy_file_rules"] == true {
            info["file_handoffs"] = json!(handoffs::list(db, id, &source)?);
        }
        if matches!(
            info["delivery_state"].as_str(),
            Some("status_report" | "report_review")
        ) {
            info["inquiry"] = handoffs::inquiry::receipt(db, id, &source)?;
        }
        if !input["reply_to"].is_null() {
            info["reply_to"] = input["reply_to"].clone();
        }
        if let Some(planning) = r.get::<_, Option<String>>(6)? {
            let mut doc: Value = serde_json::from_str(&planning)?;
            if brief {
                doc.as_object_mut()
                    .ok_or_else(Error::unavailable)?
                    .remove("plan");
            }
            info["planning"] = doc;
        }
        result.push(info);
    }
    Ok(result)
}

pub(super) fn requirements(db: &Connection, goal: &str) -> Result<Vec<Value>> {
    let mut query=db.prepare_cached("SELECT id,source_input_id,input_revision,start,end,required,state,owner_task_id,detail_json
        FROM zeek_hyper_requirements WHERE objective_id=? ORDER BY input_revision DESC,start,ordinal")?;
    let mut rows = query.query([goal])?;
    let mut data = vec![];
    while let Some(r) = rows.next()? {
        let mut item: Value = serde_json::from_str(&r.get::<_, String>(8)?)?;
        item["id"] = json!(r.get::<_, String>(0)?);
        item["source_input_id"] = json!(r.get::<_, String>(1)?);
        item["input_revision"] = json!(r.get::<_, i64>(2)?);
        item["start"] = json!(r.get::<_, i64>(3)?);
        item["end"] = json!(r.get::<_, i64>(4)?);
        item["required"] = json!(r.get::<_, bool>(5)?);
        item["state"] = json!(r.get::<_, String>(6)?);
        item["owner_task_id"] = json!(r.get::<_, Option<String>>(7)?);
        data.push(item);
    }
    validity::requirements(db, goal, &mut data)?;
    Ok(data)
}

pub(super) fn create_input(
    db: &Connection,
    req: &Call,
    chat: &str,
    existing: Option<&str>,
    body: &Value,
    plan: bool,
) -> Result<Value> {
    let text = field(body, "text")?;
    let directory_only = plan && req.prepared["directory_only"] == true;
    let (id, rev, version, active) = if let Some(id) = existing {
        if visible(db, id)? != chat {
            return Err(Error::missing());
        }
        let doc = get(db, id)?;
        if doc["review_required"] == true {
            return Err(conflict("restore_review_required"));
        }
        if doc["intent"] == "stopped" {
            return Err(conflict("objective_stopped"));
        }
        let n: i64 = db.query_row(
            "SELECT coalesce(max(input_revision),0)+1 FROM zeek_hyper_inputs WHERE objective_id=?",
            [id],
            |r| r.get(0),
        )?;
        if directory_only {
            if doc["intent"] != "active" || doc["closure"] != "open" {
                return Err(conflict("source_changed"));
            }
            // A management action in an existing project must not replace
            // its current instruction or invalidate its requirements.
            if doc["directory_status"].is_string() {
                db.execute(
                    "UPDATE zeek_hyper_objectives SET input_revision=? WHERE id=?",
                    params![n, id],
                )?;
            }
        } else {
            db.execute("UPDATE zeek_hyper_objectives SET input_revision=?,requirements_revision=requirements_revision+1,
             closure='open',summary_json=NULL WHERE id=?",params![n,id])?;
        }
        (
            id.to_owned(),
            n,
            changed(db, req, id)?,
            doc["intent"] == "active",
        )
    } else {
        let id = new_id("objective");
        db.execute(
            "INSERT INTO zeek_hyper_objectives(id,conversation_id,created_at,updated_at,title,
          intent,closure,version,control_epoch,context_epoch,input_revision,requirements_revision)
          VALUES(?1,?2,?3,?3,?4,'active','open',1,1,1,1,1)",
            params![id, chat, req.now, text],
        )?;
        event(
            db,
            req,
            "hyper.objective.changed",
            json!({"objective_id":id,"version":1}),
        )?;
        (id, 1, 1, true)
    };
    let input = new_id("instruction");
    let delivery = json!({"delivery_state":if directory_only{"workspace_registration"}else if active{"pending"}else{"held"}});
    let mut stored = body.clone();
    stored
        .as_object_mut()
        .ok_or_else(|| invalid("user_input"))?
        .remove("directory_binding");
    stored["directory_control"] = objectives::get(db, &id)?["control_epoch"].clone();
    db.execute("INSERT INTO zeek_hyper_inputs(id,objective_id,input_revision,issuer_kind,text,request_json,created_at,
        delivery_json) VALUES(?,?,?,'user',?,?,?,?)",params![input,id,rev,text,stored.to_string(),req.now,delivery.to_string()])?;
    if directory_only {
        registration::direct(db, req, &input, &req.prepared["registration"])?;
        event(
            db,
            req,
            "hyper.input.changed",
            json!({"objective_id":id,"input_id":input,"input_revision":rev}),
        )?;
        conversations::changed(db, req, chat)?;
        let version = objectives::get(db, &id)?["version"].clone();
        return Ok(
            json!({"objective_id":id,"input_id":input,"input_revision":rev,"version":version}),
        );
    }
    handoffs::register(db, req, &id, &input, &stored)?;
    if plan {
        adoption::capture(db, &input, text)?;
    }
    let preference = crate::memory::remember_preference(db, req, &input)?;
    if preference.is_some() && plan {
        db.execute("UPDATE zeek_hyper_inputs SET delivery_json=json_object('delivery_state','delivered') WHERE id=?",
            [&input])?;
        conversations::activity(db, req, chat, Some(&id), &input, rev)?;
        return Ok(
            json!({"objective_id":id,"input_id":input,"input_revision":rev,"version":version}),
        );
    }
    let parts =
        zeekagent_verification::portions(text).map_err(|_| invalid("source_input_missing"))?;
    for (start, end, line) in parts {
        db.execute("INSERT INTO zeek_hyper_requirements(id,objective_id,input_revision,source_input_id,start,end,
            required,state,detail_json) VALUES(?,?,?,?,?,?,1,'unassigned',?)",
            params![new_id("requirement"),id,rev,input,start,end,json!({"text":line,"participants":[]}).to_string()])?;
    }
    let receipt =
        json!({"objective_id":id,"input_id":input,"input_revision":rev,"version":version});
    event(
        db,
        req,
        "hyper.input.changed",
        json!({"objective_id":id,"input_id":input,"input_revision":rev}),
    )?;
    conversations::changed(db, req, chat)?;
    if plan && active {
        jobs::queue(db, req, &receipt)?;
    }
    Ok(receipt)
}

pub(super) fn submit(db: &Connection, req: &Call) -> Result<Reply> {
    if !config::enabled(db)? {
        return Err(conflict("coordination_disabled"));
    }
    let interpret = req.body["interpretation"] == "conversation";
    if !interpret && (!req.body["reply_to"].is_null() || !req.body["new_task_settings"].is_null())
        || !req.body["new_task_settings"].is_null() && !req.body["execution_settings"].is_null()
    {
        return Err(invalid("new_task_settings"));
    }
    let text = field(&req.body, "text")?;
    handoffs::validate_rules(db, &req.body["file_handoffs"])?;
    let goal = req.parameter("objective_id");
    let chat = conversations::connect(db, req, goal, text)?;
    let mut input = req.body.clone();
    input
        .as_object_mut()
        .ok_or_else(|| invalid("user_input"))?
        .remove("directory_proposal");
    if req.prepared["registration"]["binding"].is_object() && req.prepared["directory_only"] != true
    {
        input["directory_proposal"] = req.prepared["registration"].clone();
    }
    if !input["reply_to"].is_null() {
        input["reply_to"] = conversations::quote(db, &chat, &input["reply_to"])?;
    }
    if let Some(id) = goal
        && let Some(reply) = handoffs::inquiry::record(db, req, &chat, id, &input)?
    {
        return Ok(reply);
    }
    if req.prepared["directory_only"] == true {
        if !input["file_handoffs"].is_null() {
            return Err(invalid("directory_instruction_has_handoffs"));
        }
        let receipt = create_input(db, req, &chat, goal, &input, true)?;
        if interpret {
            return registration::conversation(db, req, &chat, &input, &receipt);
        }
        return Ok(Reply::json(202, receipt));
    }
    if interpret {
        return conversations::enqueue(db, req, &chat, goal, input);
    }
    Ok(Reply::json(
        202,
        create_input(db, req, &chat, goal, &input, true)?,
    ))
}

pub(super) fn stop_run(db: &Connection, req: &Call, run: &str) -> Result<()> {
    let (v, g, status): (i64, i64, String) = db.query_row(
        "SELECT version,generation,status FROM zeek_runs WHERE id=?",
        [run],
        |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
    )?;
    if matches!(
        status.as_str(),
        "cancelled" | "failed" | "succeeded" | "cancelling"
    ) {
        return Ok(());
    }
    let mut cancel = Call::new("cancelRun");
    cancel.epoch = req.epoch.clone();
    cancel.version = Some(v);
    cancel.path.insert("run_id".into(), run.into());
    cancel.body =
        json!({"expected_version":v,"expected_generation":g,"reason":"Stopped by the user."});
    execution::handle(db, &cancel)?;
    Ok(())
}

fn control(db: &Connection, req: &Call, id: &str, brief: bool) -> Result<Reply> {
    let previous = get(db, id)?;
    let v = previous["version"]
        .as_i64()
        .ok_or_else(Error::unavailable)?;
    version(req, v)?;
    let current = field(&previous, "intent")?;
    let (next, delivery) = match req.operation.as_str() {
        "pauseHyperObjective" => ("paused", "held"),
        "stopHyperObjective" => ("stopped", "cancelled"),
        "resumeHyperObjective" => ("active", "pending"),
        _ => return Err(Error::missing()),
    };
    if current == "stopped" && current != next {
        return Err(conflict("objective_stopped"));
    }
    if previous["review_required"] == true && next == "active" {
        return Err(conflict("restore_review_required"));
    }
    let new = if current != next {
        db.execute(
            "UPDATE zeek_hyper_objectives SET intent=?,control_epoch=control_epoch+1 WHERE id=?",
            [next, id],
        )?;
        db.execute("UPDATE zeek_hyper_inputs SET delivery_json=json_set(delivery_json,'$.delivery_state',?1)
          WHERE objective_id=?2 AND json_extract(delivery_json,'$.delivery_state') IN('pending','held')",[delivery,id])?;
        if next == "stopped" {
            let runs = db
                .prepare_cached(
                    "SELECT run_id FROM zeek_hyper_work_items WHERE objective_id=?
                AND management_state='managed' AND run_id IS NOT NULL",
                )?
                .query_map([id], |r| r.get::<_, String>(0))?
                .collect::<rusqlite::Result<Vec<_>>>()?;
            for run in runs {
                stop_run(db, req, &run)?;
                handoffs::revoke_run(db, req, &run)?;
            }
            db.execute("UPDATE zeek_hyper_work_items SET intent='stopped',state='stopped',version=version+1
                WHERE objective_id=? AND management_state='managed'",[id])?;
        }
        if next == "active" {
            followup::resume(db, req, id)?;
            delivery::complete(db, req, id)?;
            delivery::settled(db, req, id)?;
        }
        changed(db, req, id)?
    } else {
        v
    };
    Ok(Reply::json(202, detail(db, id, brief)?).version(new))
}

pub(super) fn progress(db: &Connection, req: &Call, id: &str) -> Result<Reply> {
    let goal = detail(db, id, true)?;
    let mut result = copy(
        &goal,
        &[
            "intent",
            "closure",
            "review_required",
            "unassigned_required",
        ],
    );
    result["captured_at"] = json!(req.now);
    result["plan_revision"] = goal["input_revision"].clone();
    result["activities"] = json!({});
    let mut stmt=db.prepare_cached("SELECT coalesce(r.status,w.state),count(*) FROM zeek_hyper_work_items w
        LEFT JOIN zeek_runs r ON w.run_id=r.id WHERE w.objective_id=? GROUP BY coalesce(r.status,w.state)")?;
    let mut rows = stmt.query([id])?;
    while let Some(row) = rows.next()? {
        let name: String = row.get(0)?;
        let name = match name.as_str() {
            "succeeded" => "execution_finished",
            "failed" | "cancelled" => "execution_failed",
            v => v,
        };
        result["activities"][name] = json!(row.get::<_, i64>(1)?);
    }
    if !goal["completion"].is_null() {
        result["delivery_id"] = goal["completion"]["id"].clone();
        result["delivery_revision"] = goal["completion"]["requirements_revision"].clone();
        result["verified_count"] = goal["completion"]["outcome_count"].clone();
    }
    Ok(ok(result))
}

pub(super) fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    if req.operation == "listHyperObjectives" {
        return list(db, req);
    }
    let id = path(req, "objective_id")?;
    let brief = query(req, "plan_view") == Some("summary");
    visible(db, id)?;
    match req.operation.as_str() {
        "getHyperObjective" => {
            let doc = detail(db, id, brief)?;
            let v = doc["version"].as_i64().ok_or_else(Error::unavailable)?;
            Ok(ok(doc).version(v))
        }
        "getHyperObjectiveProgress" => progress(db, req, id),
        "listHyperRequirements" => Ok(ok(page(db, req, requirements(db, id)?)?)),
        "listHyperObjectiveInputs" => {
            let revision = query(req, "input_revision")
                .map(str::parse::<i64>)
                .transpose()
                .map_err(|_| invalid("revision"))?;
            Ok(ok(page(db, req, inputs(db, id, revision, brief)?)?))
        }
        _ => control(db, req, id, brief),
    }
}
