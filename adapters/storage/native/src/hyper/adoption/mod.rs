//! An existing development is pinned on the user's input, never on model text.
//! A candidate is a read model. Explicit selection must pass fresh owner,
//! generation, permission, route and workspace checks in the writer.
use super::*;
use std::collections::BTreeSet;
use zeekagent_coordination::adoption::{existing, references};

mod selection;
pub(super) use selection::checked;
use selection::{Source, find};

fn changed() -> Error {
    conflict("adoption_source_changed")
}

pub(super) fn capture(db: &Connection, request: &str, text: &str) -> Result<()> {
    for key in references(text).into_iter().collect::<BTreeSet<_>>() {
        let rows = find(db, None, Some(&key), None)?;
        let pins = rows
            .into_iter()
            .map(|s| {
                copy(
                    &s.public,
                    &["workspace_id", "session_id", "run_id", "source_version"],
                )
            })
            .collect::<Vec<_>>();
        db.execute("INSERT INTO zeek_hyper_reference_pins(request_id,reference,candidates_json) VALUES(?,?,?)",
            params![request,key,serde_json::to_string(&pins)?])?;
    }
    Ok(())
}

fn allowed(target: &Value, item: &Value) -> bool {
    if let Some(ws) = target["workspace"]["id"].as_str() {
        if item["workspace_id"] != ws {
            return false;
        }
    } else if let Some(items) = target["candidates"].as_array()
        && !items.is_empty()
        && !items.iter().any(|w| w["id"] == item["workspace_id"])
    {
        return false;
    }
    true
}

fn targets_for(db: &Connection, input: &str, text: &str) -> Result<Vec<Source>> {
    let mut valid: Option<Vec<Source>> = None;
    for key in references(text) {
        let raw: String = db
            .prepare_cached(
                "SELECT candidates_json FROM zeek_hyper_reference_pins
            WHERE request_id=? AND reference=?",
            )?
            .query_row([input, &key], |r| r.get(0))
            .optional()?
            .ok_or_else(changed)?;
        let pins: Vec<Value> = serde_json::from_str(&raw)?;
        let options = find(db, None, Some(&key), None)?;
        if let Some(rows) = &mut valid {
            rows.retain(|r| {
                options
                    .iter()
                    .any(|s| s.public["run_id"] == r.public["run_id"])
            });
        } else {
            valid = Some(options)
        }
        if let Some(rows) = &mut valid {
            rows.retain(|r| {
                pins.iter().any(|old| {
                    old["run_id"] == r.public["run_id"]
                        && old["source_version"] == r.public["source_version"]
                })
            });
        }
    }
    Ok(valid.unwrap_or_default())
}

pub(super) fn plan(
    db: &Connection,
    target: &mut Value,
    source: &str,
    prior: bool,
) -> Result<Option<Source>> {
    let keys = references(source);
    if keys.is_empty() && (prior || !existing(source)) {
        return Ok(None);
    }
    target["existing_task_required"] = json!(true);
    if target["workspace"].is_object() {
        target["state"] = json!("needs_choice");
        target["candidates"] = json!([]);
    }
    if !keys.is_empty() {
        let reference = keys
            .iter()
            .min_by_key(|k| {
                if k.starts_with("run_") {
                    0
                } else if k.starts_with("session_") {
                    2
                } else {
                    1
                }
            })
            .ok_or_else(changed)?;
        target["original_execution_ref"] = json!(reference);
        let list = targets_for(db, field(target, "source_input_id")?, source)?;
        if list.len() == 1 {
            let item = list.into_iter().next().ok_or_else(changed)?;
            if !allowed(target, &item.public) {
                return Err(changed());
            }
            link(db, target, &item)?;
            return Ok(Some(item));
        }
        target["state"] = json!("needs_choice");
    }
    Ok(None)
}

fn link(db: &Connection, target: &mut Value, source: &Source) -> Result<()> {
    if !allowed(target, &source.public) {
        return Err(changed());
    }
    let ws = directory::registered(db)?
        .into_iter()
        .find(|w| w.id == source.public["workspace_id"])
        .ok_or_else(changed)?;
    if target["workspace"].is_object() && target["workspace"] != json!(ws) {
        return Err(changed());
    }
    let model = field(&source.policy, "model_ref")?;
    let selected = preferences::validate_route(db, &ws.id, None, &json!({"model_ref":model}))?;
    let binding = providers::load_binding(db, Some(&ws.id), &selected)?;
    handoffs::check_route(db, field(&source.public, "session_id")?, &binding)?;
    target["workspace"] = json!(ws);
    target["adoption_run_id"] = source.public["run_id"].clone();
    target["basis"] = json!(if source.live {
        "native_run"
    } else {
        "native_task"
    });
    target["state"] = json!("registered");
    target["existing_task_required"] = json!(false);
    target["candidates"] = json!([]);
    Ok(())
}

pub(super) fn reserve(
    db: &Connection,
    target: &Value,
    source: &Source,
    version: i64,
) -> Result<()> {
    let run = field(&source.public, "run_id")?;
    db.execute("UPDATE zeek_hyper_adoptions SET state='released' WHERE run_id=? AND state='selected'
            AND (EXISTS(SELECT 1 FROM zeek_hyper_objectives g WHERE g.id=objective_id AND g.intent='stopped')
             OR EXISTS(SELECT 1 FROM zeek_hyper_work_items t WHERE t.id=task_id
               AND (t.intent='stopped' OR t.management_state<>'managed')))",[run])?;
    let n = db.execute(
        "INSERT INTO zeek_hyper_adoptions(resolution_id,objective_id,run_id,source_version,
         selected_version,state,detail_json) VALUES(?,?,?,?,?,'selected',?) ON CONFLICT DO NOTHING",
        params![
            field(target, "id")?,
            field(target, "objective_id")?,
            run,
            field(&source.public, "source_version")?,
            version,
            copy(
                &source.public,
                &["workspace_id", "session_id", "development_id", "run_status"]
            )
            .to_string()
        ],
    )?;
    if n != 1 {
        return Err(changed());
    }
    Ok(())
}

pub(super) fn bind(db: &Connection, task: &str, target: &Value, meta: &mut Value) -> Result<bool> {
    let Some(run) = target["adoption_run_id"].as_str() else {
        return Ok(false);
    };
    let id = field(target, "id")?;
    let stamp: String = db
        .query_row(
            "SELECT source_version FROM zeek_hyper_adoptions
        WHERE resolution_id=? AND run_id=? AND state='selected' AND task_id IS NULL",
            [id, run],
            |r| r.get(0),
        )
        .optional()?
        .ok_or_else(changed)?;
    let source = checked(db, run, &stamp, Some(id))?;
    let max =
        preferences::limit(meta)?.min(preferences::level(&source.policy["permission_level"])?);
    meta["requested_settings"] = source.policy;
    meta["requested_settings"]["permission_level"] = json!(max);
    meta["permission_ceiling"] = json!(max);
    meta["adoption_resolution"] = json!(id);
    db.execute(
        "UPDATE zeek_hyper_adoptions SET task_id=? WHERE resolution_id=?",
        [task, id],
    )?;
    Ok(source.live)
}

pub(super) fn predecessor(
    db: &Connection,
    task: &str,
    meta: &Value,
) -> Result<Option<followup::Selection>> {
    if let Some(run) = meta["predecessor"].as_str() {
        return followup::select(db, task, run).map(Some);
    }
    let Some(choice) = meta["adoption_resolution"].as_str() else {
        return Ok(None);
    };
    let entry: (String, String) = db
        .query_row(
            "SELECT run_id,source_version FROM zeek_hyper_adoptions
        WHERE task_id=? AND resolution_id=? AND state='selected'",
            [task, choice],
            |r| Ok((r.get(0)?, r.get(1)?)),
        )
        .optional()?
        .ok_or_else(changed)?;
    let source = checked(db, &entry.0, &entry.1, Some(choice))?;
    if source.live {
        return Err(changed());
    }
    Ok(Some(followup::Selection {
        session: field(&source.public, "session_id")?.to_string(),
        development: field(&source.public, "development_id")?.to_string(),
        model: field(&source.policy, "model_ref")?.to_string(),
    }))
}

pub(super) fn received(db: &Connection, task: &str, meta: &Value) -> Result<()> {
    if let Some(key) = meta["adoption_resolution"].as_str() {
        if db.execute(
            "UPDATE zeek_hyper_adoptions SET state='accepted' WHERE resolution_id=? AND task_id=?
           AND state='selected'",
            [key, task],
        )? != 1
        {
            return Err(changed());
        }
        db.execute("UPDATE zeek_hyper_targets SET detail_json=json_set(detail_json,'$.instruction_received',json('true'))
           WHERE id=? AND work_item_id=?",[key,task])?;
    }
    Ok(())
}

fn list(db: &Connection, req: &Call) -> Result<Reply> {
    let target = if let Some(id) = query(req, "resolution_id") {
        let goal: String = db
            .query_row(
                "SELECT objective_id FROM zeek_hyper_targets WHERE id=?",
                [id],
                |r| r.get(0),
            )
            .optional()?
            .ok_or_else(Error::missing)?;
        visible(db, &goal)?;
        targets::get(db, &goal, id)?
    } else {
        Value::Null
    };
    let ws = query(req, "workspace_id");
    let reference = target["original_execution_ref"].as_str();
    let mut options = find(db, ws, reference, None)?;
    if target["work_item_id"].is_string() {
        options.clear()
    }
    if let Some(key) = reference {
        let Some(raw)=db.query_row("SELECT candidates_json FROM zeek_hyper_reference_pins WHERE request_id=? AND reference=?",
           [field(&target,"source_input_id")?,key],|r|r.get::<_,String>(0)).optional()? else{return Err(changed())};
        let pinned: Vec<Value> = serde_json::from_str(&raw)?;
        options.retain(|s| {
            pinned.iter().any(|p| {
                p["run_id"] == s.public["run_id"]
                    && p["source_version"] == s.public["source_version"]
            })
        });
    }
    let records = options
        .into_iter()
        .filter_map(|s| allowed(&target, &s.public).then_some(s.public))
        .collect();
    Ok(ok(page(db, req, records)?))
}

pub(super) fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    if req.operation == "listHyperAdoptionCandidates" {
        return list(db, req);
    }
    let goal = path(req, "objective_id")?;
    let key = field(&req.body, "resolution_id")?;
    let run = field(&req.body, "run_id")?;
    let stamp = field(&req.body, "source_version")?;
    let mut target = targets::guard(db, req, goal, key)?;
    let v = req.version.ok_or_else(changed)?;
    let item = checked(db, run, stamp, None)?;
    if let Some(reference) = target["original_execution_ref"].as_str() {
        let raw:String=db.query_row("SELECT candidates_json FROM zeek_hyper_reference_pins WHERE request_id=? AND reference=?",
           [field(&target,"source_input_id")?,reference],|r|r.get(0)).optional()?.ok_or_else(changed)?;
        let pinned: Vec<Value> = serde_json::from_str(&raw)?;
        if !pinned
            .iter()
            .any(|p| p["run_id"] == run && p["source_version"] == stamp)
        {
            return Err(changed());
        }
    }
    link(db, &mut target, &item)?;
    reserve(db, &target, &item, v)?;
    target["version"] = json!(v + 1);
    db.execute(
        "UPDATE zeek_hyper_targets SET detail_json=? WHERE id=?",
        params![target.to_string(), key],
    )?;
    targets::notice(db, req, &target)?;
    targets::materialize(db, req, goal, field(&target, "source_input_id")?)?;
    objectives::changed(db, req, goal)?;
    Ok(ok(targets::get(db, goal, key)?).version(v + 1))
}
