//! Rebuild the coordination read model from authenticated, stopped history.
//! A historical completion is useful to the reader but cannot authorize a
//! worker, become a new verification receipt or reserve a model slot.
use super::*;
use crate::conversations::digest;
use std::collections::{BTreeMap, BTreeSet};
mod delivery;
mod intake;
mod notices;
mod tasks;
pub(crate) use intake::verify as verify_intake;

type Index = BTreeMap<String, Value>;
fn bad() -> Error {
    invalid("coordination_history")
}
fn decode(v: &Value) -> Result<Value> {
    match v {
        Value::Null => Ok(Value::Null),
        Value::String(s) => serde_json::from_str(s).map_err(|_| bad()),
        _ => Ok(v.clone()),
    }
}
fn int(row: &Value, key: &str) -> Result<i64> {
    row[key].as_i64().ok_or_else(bad)
}
fn flag(row: &Value, key: &str) -> bool {
    row[key] == true || row[key] == 1
}
fn index(db: &Connection, table: &str, key: &str) -> Result<Index> {
    let mut out = Index::new();
    crate::history::retained(db, table, |row| {
        if out.insert(field(&row, key)?.to_owned(), row).is_some() {
            return Err(bad());
        }
        Ok(())
    })?;
    Ok(out)
}

fn settings(db: &Connection) -> Result<()> {
    crate::history::retained(db, "zeek_service_meta", |row| {
        match row["key"].as_str() {
            Some("hyperagent.coordinator_model") => {
                let doc = decode(&row["value_json"])?;
                db.execute("UPDATE zeek_hyper_config SET version=?,enabled=?,dispatch_enabled=?,ceiling=?,model_ref=?
                    WHERE id=1",params![int(&row,"version")?,flag(&doc,"enabled"),flag(&doc,"dispatch_enabled"),
                    doc["max_active_work_items"].as_i64().unwrap_or(5),config::original_choice(&doc)?])?;
            }
            Some("hyperagent.notification_preferences") => {
                let mut doc = decode(&row["value_json"])?;
                doc["version"] = json!(int(&row, "version")?);
                db.execute(
                    "UPDATE zeek_hyper_config SET preferences=? WHERE id=1",
                    [doc.to_string()],
                )?;
            }
            _ => intake::restore(db, &row)?,
        }
        Ok(())
    })
}

fn conversations(db: &Connection) -> Result<()> {
    crate::history::retained(db, "zeek_hyper_conversations", |c| {
        db.execute(
            "INSERT INTO zeek_hyper_conversations(id,title,created_at,updated_at) VALUES(?,?,?,?)",
            params![
                field(&c, "id")?,
                field(&c, "title")?,
                field(&c, "created_at")?,
                field(&c, "updated_at")?
            ],
        )?;
        Ok(())
    })?;
    let chats = index(db, "zeek_hyper_conversation_objectives", "objective_id")?;
    crate::history::retained(db, "zeek_hyper_objectives", |o| {
        let id = field(&o, "id")?;
        let parent = chats.get(id).ok_or_else(bad)?;
        let hold = flag(&o, "review_required") || o["closure"] == "open";
        db.execute("INSERT INTO zeek_hyper_objectives(id,conversation_id,created_at,updated_at,version,
             title,intent,closure,control_epoch,context_epoch,input_revision,requirements_revision,review_required,restore_id)
             VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",params![
             id,field(parent,"conversation_id")?,field(&o,"created_at")?,field(&o,"updated_at")?,int(&o,"version")?,
             field(&o,"title")?,field(&o,"intent")?,field(&o,"closure")?,int(&o,"control_epoch")?,
             int(&o,"context_epoch")?,int(&o,"input_revision")?,int(&o,"requirements_revision")?,hold,
             hold.then(||format!("restore-{id}"))])?;
        Ok(())
    })?;
    crate::history::retained(db, "zeek_hyper_conversation_turns", |turn| {
        let chat = field(&turn, "conversation_id")?;
        let request = decode(&turn["body"])?;
        field(&request, "text")?;
        let mut response = copy(&turn, &["reply", "reason", "model_ref", "input_id"]);
        let goal = turn["objective_id"].as_str();
        if let Some(goal) = goal
            && visible(db, goal)? != chat
        {
            return Err(bad());
        }
        let mut status = field(&turn, "status")?;
        if status == "pending" {
            // No pending completion is re-submitted as a side effect of import.
            status = "failed";
            response["reason"] = json!("review_previous_request");
        }
        db.execute("INSERT INTO zeek_hyper_turns(
            id,conversation_id,objective_id,job_id,status,requested_at,responded_at,request_json,response_json,revision)
            VALUES(?,?,?,(SELECT id FROM zeek_jobs WHERE id=?),?,?,?,?,?,1)",
            params![field(&turn,"id")?,chat,goal,turn["job_id"].as_str(),status,field(&turn,"created_at")?,
            turn["responded_at"].as_str(),request.to_string(),response.to_string()])?;
        Ok(())
    })
}

fn user_inputs(db: &Connection) -> Result<()> {
    let mut plans = Index::new();
    crate::history::retained(db, "zeek_hyper_conversation_turns", |t| {
        if let Some(id) = t["input_id"].as_str() {
            let proposal = decode(&t["proposal"])?;
            if proposal["plan"].is_object() {
                plans.insert(id.to_owned(),json!({"status":"proposed","job_id":t["job_id"],"model_ref":t["model_ref"],
                   "responded_at":t["responded_at"],"summary":proposal["plan"]["summary"],"plan":proposal["plan"]}));
            }
        }
        Ok(())
    })?;
    crate::history::retained(db, "zeek_hyper_transitions", |t| {
        if t["action"] != "coordinate_input" {
            return Ok(());
        }
        let key = field(&t, "cause_ref")?;
        if plans.contains_key(key) {
            return Ok(());
        }
        let binding = decode(&t["coordinator_binding_snapshot"])?;
        let status = t["status"]
            .as_str()
            .filter(|v| matches!(*v, "proposed" | "blocked" | "cancelled" | "superseded"))
            .unwrap_or("held");
        plans.insert(
            key.into(),
            json!({"status":status,"job_id":t["job_id"],"model_ref":binding["model_ref"],
            "reason":t["reason"],"responded_at":t["updated_at"]}),
        );
        Ok(())
    })?;
    crate::history::retained(db, "zeek_hyper_inputs", |i| {
        if i["issuer_kind"] != "user" {
            return Ok(());
        }
        let id = field(&i, "id")?;
        let goal = field(&i, "objective_id")?;
        let version = int(&i, "input_revision")?;
        let text = field(&i, "text")?;
        let mut request =
            json!({"text":text,"execution_settings":decode(&i["execution_settings"])?});
        let linked: Option<String> = db
            .prepare_cached(
                "SELECT request_json FROM zeek_hyper_turns
                WHERE objective_id=? AND json_extract(response_json,'$.input_id')=?",
            )?
            .query_row([goal, id], |r| r.get(0))
            .optional()?;
        if let Some(body) = linked {
            let source: Value = serde_json::from_str(&body)?;
            if let Some(quote) = source.get("reply_to") {
                request["reply_to"] = quote.clone()
            }
        }
        let plan = plans.remove(id).map(|mut p| {
            p["input_revision"] = json!(version);
            p.to_string()
        });
        let mut delivery = json!({"delivery_state":i["delivery_state"],"deliveries":[]});
        if i["profile_edit"].is_string() {
            delivery["profile_edit"] = decode(&i["profile_edit"])?
        }
        db.execute("INSERT INTO zeek_hyper_inputs(id,objective_id,input_revision,issuer_kind,text,request_json,
            created_at,planning_json,delivery_json) VALUES(?,?,?,'user',?,?,?,?,?)",
            params![id,goal,version,text,request.to_string(),field(&i,"created_at")?,plan,delivery.to_string()])?;
        Ok(())
    })
}

fn phase(key: &'static str) -> impl FnOnce(Error) -> Error {
    move |error| {
        if error.details["check"].is_string() {
            error
        } else {
            error.details(json!({"check":key}))
        }
    }
}

pub(crate) fn import_history(db: &Connection) -> Result<Vec<String>> {
    let mut blockers = BTreeSet::new();
    settings(db).map_err(phase("history_hyper_config"))?;
    conversations(db).map_err(phase("history_hyper_conversations"))?;
    user_inputs(db).map_err(phase("history_hyper_inputs"))?;
    tasks::restore(db, &mut blockers).map_err(phase("history_hyper_work_items"))?;
    super::purpose::restore(db).map_err(phase("history_hyper_work_items"))?;
    delivery::restore(db, &mut blockers).map_err(phase("history_hyper_delivery"))?;
    notices::restore(db).map_err(phase("history_hyper_notices"))?;
    super::context::import_history(db).map_err(phase("history_hyper_context"))?;
    blockers.extend(super::handoffs::import_history(db).map_err(phase("history_hyper_handoffs"))?);
    let mut request = Call::new("restoreCoordination");
    request.epoch = db.query_row("SELECT epoch FROM native_profile WHERE id=1", [], |r| {
        r.get(0)
    })?;
    let pending = db
        .prepare("SELECT id FROM zeek_hyper_objectives WHERE review_required=1")?
        .query_map([], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for id in pending {
        super::handoffs::restore(db, &request, &id).map_err(phase("history_hyper_restore"))?;
    }
    Ok(blockers.into_iter().collect())
}
