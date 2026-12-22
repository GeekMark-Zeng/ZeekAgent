//! Questions, answers and steering are committed before their effects. The
//! worker consumes an ordered batch once at a checked generation boundary.
use std::collections::BTreeMap;

use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_kernel::Transition;

use super::{Lease, Status, conflict, field, queue::schedule, runs::Run, transaction};
use crate::{
    Call, Error, Reply, Result,
    conversations::{NewMessage, admission, append_message},
    new_id,
};

pub struct Boundary {
    pub lease: Lease,
    pub applied: Vec<Value>,
}

fn invalid(message: &str) -> Error {
    Error::new(422, "invalid_request", message)
}

fn schema(value: &Value) -> Result<jsonschema::Validator> {
    // Neither the network nor a local-file resolver is enabled for schemas
    // originating in a model or extension.
    if !value.is_object() {
        return Err(invalid("The question requires an input schema."));
    }
    jsonschema::options()
        .with_draft(jsonschema::Draft::Draft202012)
        .build(value)
        .map_err(|_| invalid("Invalid question input schema."))
}

pub(super) fn ask(
    db: &Connection,
    req: &Call,
    run: &Run,
    prompt: &str,
    input_schema: &Value,
    reason: &str,
) -> Result<()> {
    schema(input_schema)?;
    if let Some(inner) = input_schema.get("x-zeek-workflow-resume-schema") {
        if !run.config["workflow"].is_object()
            && !crate::workflows::waiting_tool(db, &run.id, run.generation)?
        {
            return Err(invalid(
                "Only a workflow can request a structured decision.",
            ));
        }
        schema(inner)?;
    }
    if (reason == "mcp_elicitation") != input_schema.get("x-zeek-mcp-resume-schema").is_some() {
        return Err(invalid("Missing MCP decision binding."));
    }
    let id = new_id("question");
    let question = json!({
       "id":id,"version":1,"created_at":req.now,"updated_at":req.now,
       "run_id":run.id,"generation":run.generation,"status":"pending",
       "prompt":prompt,"input_schema":input_schema,"reason":reason,"input_id":null
    });
    db.execute(
        "INSERT INTO zeek_run_questions(id,version,created_at,updated_at,run_id,generation,status,prompt,
         input_schema,reason,snapshot_json) VALUES(?1,1,?2,?2,?3,?4,'pending',?5,?6,?7,?8)",
        params![id,req.now,run.id,run.generation,prompt,input_schema.to_string(),reason,question.to_string()]
    )?;
    run.event(
        db,
        req,
        "input.request",
        json!({
            "question_id":id,"prompt":prompt,"input_schema":input_schema,"reason":reason
        }),
    )
}

fn answer(
    db: &Connection,
    req: &Call,
    run: &Run,
    question: &str,
    input: &str,
    data: &Value,
) -> Result<()> {
    let (status,request,reason):(String,String,String)=db.query_row(
        "SELECT status,input_schema,reason FROM zeek_run_questions WHERE id=? AND run_id=? AND generation=?",
        params![question,run.id,run.generation],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))
    ).optional()?.ok_or_else(Error::missing)?;
    if status != "pending" {
        return Err(conflict(
            "The question already has an answer or was superseded.",
        ));
    }
    let request: Value = serde_json::from_str(&request)?;
    if !schema(&request)?.is_valid(data) {
        return Err(invalid(
            "The answer does not match the question input schema.",
        ));
    }
    if reason == "mcp_elicitation" {
        zeekagent_mcp::elicitation::validate_answer(&request, data)
            .map_err(|_| invalid("The MCP answer does not satisfy the requested fields."))?;
        crate::configuration::mcp_rounds::check_answer(
            db,
            &run.id,
            run.generation,
            &run.session,
            &request,
        )?;
    }
    if let Some(inner) = request.get("x-zeek-workflow-resume-schema") {
        let rejected =
            || invalid("The answer must contain one JSON decision matching the workflow schema.");
        let block = &data["content_blocks"][0];
        if (!run.config["workflow"].is_object()
            && !crate::workflows::waiting_tool(db, &run.id, run.generation)?)
            || !data["attachments"].as_array().is_some_and(Vec::is_empty)
            || !data["content_blocks"]
                .as_array()
                .is_some_and(|items| items.len() == 1)
            || block["type"] != "text"
        {
            return Err(rejected());
        }
        let text = block["text"].as_str().ok_or_else(rejected)?;
        let value = zeekagent_domain::strict_json(text).map_err(|_| rejected())?;
        if !schema(inner)?.is_valid(&value) {
            return Err(rejected());
        }
    }
    if db.execute(
        "UPDATE zeek_run_questions SET status='answer_received',input_id=?1,version=version+1,updated_at=?2,
          snapshot_json=json_set(snapshot_json,'$.status','answer_received','$.version',version+1,
             '$.updated_at',?2,'$.input_id',?1)
         WHERE id=?3 AND run_id=?4 AND generation=?5 AND status='pending' AND input_id IS NULL",
        params![input,req.now,question,run.id,run.generation]
    )?!=1 {return Err(conflict("The question changed."));}
    Ok(())
}

pub(super) fn submit(db: &Connection, req: &Call) -> Result<Reply> {
    transaction(db, req)?;
    let mut run = Run::load(db, req.parameter("run_id").ok_or_else(Error::missing)?)?;
    run.check_version(req)?;
    run.check_generation(
        req.body["expected_generation"]
            .as_i64()
            .ok_or_else(|| invalid("Missing generation."))?,
    )?;
    let kind = match req.body["kind"].as_str() {
        Some("answer")
            if req.body["question_id"]
                .as_str()
                .is_some_and(|s| !s.is_empty()) =>
        {
            "answer"
        }
        Some("steer") if req.body.get("question_id").is_none() => "steer",
        _ => {
            return Err(invalid(
                "An answer requires one question. Steering cannot answer a question.",
            ));
        }
    };
    let is_answer = kind == "answer";
    run.plan(db, Transition::AcceptInput { answer: is_answer })?;
    let data = admission::input(&req.body, false)?;
    if ["mentioned_agents", "selected_skill_ids"]
        .iter()
        .any(|k| data[*k].as_array().is_some_and(|a| !a.is_empty()))
    {
        return Err(invalid(
            "Answers and unbound steering cannot introduce a different tool or specialist.",
        ));
    }
    admission::check_references(db, &data, Some(&run.session))?;
    let id = new_id("input");
    let item = json!({
        "id":id,"version":1,"created_at":req.now,"updated_at":req.now,"run_id":run.id,
        "kind":kind,"status":"pending","expected_generation":run.generation,"applied_generation":null,
        "input":data,"question_id":req.body["question_id"]
    });
    db.execute(
        "INSERT INTO zeek_run_inputs(id,version,created_at,updated_at,run_id,status,
         expected_generation,snapshot_json) VALUES(?1,1,?2,?2,?3,'pending',?4,?5)",
        params![id, req.now, run.id, run.generation, item.to_string()],
    )?;
    if is_answer {
        answer(db, req, &run, field(&item, "question_id")?, &id, &data)?;
    }
    run.snapshot["pending_input_ids"]
        .as_array_mut()
        .ok_or_else(Error::unavailable)?
        .push(json!(id));
    run.save(db, req)?;
    run.event(
        db,
        req,
        "input.accepted",
        json!({"input_id":id,"status":"pending","applied_generation":null}),
    )?;
    if is_answer && run.status == Status::WaitingInput && !run.facts(db)?.pending_question {
        schedule(db, req, &run, "answer")?;
    }
    Ok(Reply::json(202, item)
        .version(1)
        .location(format!("/api/v1/runs/{}", run.id)))
}

pub(super) fn pending(db: &Connection, run: &Run) -> Result<Vec<Value>> {
    let ids = run.snapshot["pending_input_ids"]
        .as_array()
        .ok_or_else(Error::unavailable)?;
    let mut stmt=db.prepare_cached(
        "SELECT id,snapshot_json FROM zeek_run_inputs WHERE run_id=? AND status='pending'
         AND json_extract(snapshot_json,'$.id')=id AND json_extract(snapshot_json,'$.run_id')=run_id
         AND json_extract(snapshot_json,'$.expected_generation')=expected_generation
         AND json_extract(snapshot_json,'$.status')=status AND json_extract(snapshot_json,'$.version')=version"
    )?;
    let mut rows = stmt
        .query_map([&run.id], |r| {
            Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
        })?
        .collect::<rusqlite::Result<BTreeMap<_, _>>>()?;
    if rows.len() != ids.len() {
        return Err(conflict(
            "The pending input records require reconciliation.",
        ));
    }
    ids.iter()
        .map(|id| {
            let raw = rows
                .remove(id.as_str().ok_or_else(Error::unavailable)?)
                .ok_or_else(|| conflict("The pending input identities changed."))?;
            Ok(serde_json::from_str(&raw)?)
        })
        .collect()
}

pub(super) fn settle(
    db: &Connection,
    req: &Call,
    run: &Run,
    item: &mut Value,
    status: &str,
    generation: Option<i64>,
) -> Result<()> {
    let id = field(item, "id")?.to_owned();
    let version = item["version"].as_i64().ok_or_else(Error::unavailable)?;
    item["version"] = json!(version.checked_add(1).ok_or_else(Error::unavailable)?);
    item["updated_at"] = json!(req.now);
    item["status"] = json!(status);
    item["applied_generation"] = json!(generation);
    if db.execute(
        "UPDATE zeek_run_inputs SET version=version+1,updated_at=?,status=?,snapshot_json=?
         WHERE id=? AND run_id=? AND status='pending' AND version=?",
        params![req.now, status, item.to_string(), id, run.id, version],
    )? != 1
    {
        return Err(conflict("The input was already processed."));
    }
    if let Some(question) = item["question_id"].as_str() {
        let selected = if status == "applied" {
            "answered"
        } else {
            "superseded"
        };
        if db.execute(
            "UPDATE zeek_run_questions SET status=?1,updated_at=?2,version=version+1,
             snapshot_json=json_set(snapshot_json,'$.version',version+1,'$.updated_at',?2,'$.status',?1)
             WHERE id=?3 AND run_id=?4 AND input_id=?5 AND status='answer_received' AND generation=?6",
            params![selected,req.now,question,run.id,id,item["expected_generation"].as_i64()]
        )?!=1{return Err(conflict("The question is no longer bound to this answer."));}
    }
    let mut scope = run.scope();
    scope["generation"] = json!(generation.unwrap_or(run.generation));
    crate::emit(
        db,
        req,
        "input.applied",
        json!({"input_id":id,"status":status,"applied_generation":generation}),
        scope,
    )?;
    Ok(())
}

pub(super) fn materialize(db: &Connection, req: &Call, run: &Run, item: &Value) -> Result<()> {
    let data = &item["input"];
    admission::check_references(db, data, Some(&run.session))?;
    let mut blocks = admission::message_blocks(data)?;
    if let Some(question) = item["question_id"].as_str() {
        let (prompt,spec,reason):(String,String,String)=db.query_row(
            "SELECT prompt,input_schema,reason FROM zeek_run_questions WHERE run_id=? AND id=? AND input_id=?",
            params![run.id,question,field(item,"id")?],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))
        )?;
        if !schema(&serde_json::from_str(&spec)?)?.is_valid(data) {
            return Err(conflict("The answer does not match the stored question."));
        }
        if reason == "mcp_elicitation" {
            // The response belongs solely to this MCP round. It is not a
            // new instruction, memory source, or input for another model.
            return Ok(());
        }
        if let Some(text) = blocks.iter_mut().find(|block| block["type"] == "text") {
            text["data"] = json!({"kind":"question_answer","question_id":question,"prompt":prompt});
        }
    }
    let msg = append_message(
        db,
        req,
        NewMessage {
            session_id: &run.session,
            turn_id: Some(&run.turn),
            invocation_id: None,
            attempt_id: None,
            role: "user",
            agent_name: None,
            status: "completed",
            blocks,
            source_ids: vec![field(item, "id")?.to_owned()],
        },
    )?;
    let mut scope = run.scope();
    scope["generation"] = item["applied_generation"].clone();
    crate::emit(
        db,
        req,
        "message.completed",
        json!({
            "message_id":msg["id"],"content_digest":msg["content_digest"],
            "message_url":format!("/api/v1/messages/{}",field(&msg,"id")?)
        }),
        scope,
    )?;
    Ok(())
}

pub(super) fn reject(db: &Connection, req: &Call, run: &mut Run, input: &str) -> Result<()> {
    let mut item = pending(db, run)?
        .into_iter()
        .find(|item| item["id"] == input)
        .ok_or_else(|| conflict("The input is no longer pending."))?;
    settle(db, req, run, &mut item, "rejected", None)?;
    run.snapshot["pending_input_ids"]
        .as_array_mut()
        .ok_or_else(Error::unavailable)?
        .retain(|id| id != input);
    run.save(db, req)
}

pub(super) fn cancel(db: &Connection, req: &Call, run: &mut Run, failed: bool) -> Result<()> {
    let mut retain = Vec::new();
    for mut item in pending(db, run)? {
        if failed && item["kind"] == "steer" && item["expected_generation"] == run.generation {
            retain.push(item["id"].clone());
        } else {
            settle(db, req, run, &mut item, "rejected", None)?;
        }
    }
    run.snapshot["pending_input_ids"] = Value::Array(retain);
    db.execute(
        "UPDATE zeek_run_questions SET status='cancelled',version=version+1,updated_at=?1,
         snapshot_json=json_set(snapshot_json,'$.status','cancelled','$.version',version+1,'$.updated_at',?1)
         WHERE run_id=?2 AND status IN ('pending','answer_received')",
        params![req.now,run.id]
    )?;
    Ok(())
}

pub fn boundary(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    preserve_generation: bool,
) -> Result<Boundary> {
    let mut run = Run::leased(db, req, lease)?;
    run.current_authority(db)?;
    run.plan(db, Transition::ApplyInputs)?;
    let items = pending(db, &run)?;
    let advance = !preserve_generation
        && items
            .iter()
            .any(|item| item["kind"] == "steer" && item["expected_generation"] == run.generation);
    let next = run
        .generation
        .checked_add(i64::from(advance))
        .ok_or_else(Error::unavailable)?;
    let mut applied = Vec::new();
    if !items.is_empty() {
        if advance
            && db
                .prepare_cached("SELECT 1 FROM zeek_attempts WHERE run_id=? AND status='running'")?
                .exists([&run.id])?
        {
            return Err(conflict(
                "Finish the current attempt before applying steering.",
            ));
        }
        for mut item in items {
            if item["expected_generation"] == run.generation {
                settle(db, req, &run, &mut item, "applied", Some(next))?;
                materialize(db, req, &run, &item)?;
                applied.push(item);
            } else {
                settle(db, req, &run, &mut item, "superseded", None)?;
            }
        }
        run.snapshot["pending_input_ids"] = json!([]);
        if advance {
            super::approvals::withdraw(db, req, Some(&run.id), None, run.scope())?;
            run.snapshot["pending_approval_ids"] = json!([]);
        }
        run.snapshot["generation"] = json!(next);
        run.save(db, req)?;
    }
    Ok(Boundary {
        lease: run.lease(req, &lease.worker)?,
        applied,
    })
}
