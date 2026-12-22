//! Planning can name or search for a workspace. Only an unambiguous original
//! reference or a version-checked decision may establish the binding.
use super::*;

use zeekagent_coordination::directory::{candidates, normalized};

pub(super) fn notice(db: &Connection, req: &Call, target: &Value) -> Result<()> {
    let goal = field(target, "objective_id")?;
    let key = field(target, "id")?;
    if target["state"]=="registered"&&!db.prepare_cached(
        "SELECT 1 FROM zeek_hyper_notifications WHERE objective_id=? AND subject_id=? AND purpose='workspace_choice'"
    )?.exists([goal,key])?{return Ok(())}
    let source =
        json!({"kind":"target","id":key,"version":target["version"],"label":target["outcome"]});
    notices::publish(
        db,
        req,
        goal,
        "workspace_choice",
        key,
        if target["state"] == "registered" {
            "resolved"
        } else {
            "pending"
        },
        &[source],
    )
}

fn list(db: &Connection, req: &Call, goal: &str) -> Result<Reply> {
    let filter = query(req, "input_revision")
        .map(str::parse::<i64>)
        .transpose()
        .map_err(|_| invalid("invalid_revision"))?;
    let mut stmt = db.prepare_cached(
        "SELECT t.detail_json FROM zeek_hyper_targets t
        JOIN zeek_hyper_inputs i ON t.input_id=i.id AND t.objective_id=i.objective_id
        WHERE t.objective_id=?1 AND (?2 IS NULL OR i.input_revision=?2) AND (?3 IS NULL OR t.id=?3)
        ORDER BY i.input_revision DESC,t.proposal_index",
    )?;
    let mut rows = stmt.query(params![goal, filter, query(req, "resolution_id")])?;
    let mut data = vec![];
    while let Some(r) = rows.next()? {
        data.push(serde_json::from_str(&r.get::<_, String>(0)?)?);
    }
    Ok(ok(page(db, req, data)?))
}

pub(super) fn get(db: &Connection, goal: &str, id: &str) -> Result<Value> {
    let s: String = db
        .query_row(
            "SELECT detail_json FROM zeek_hyper_targets WHERE id=? AND objective_id=?",
            [id, goal],
            |r| r.get(0),
        )
        .optional()?
        .ok_or_else(Error::missing)?;
    Ok(serde_json::from_str(&s)?)
}

pub(super) fn guard(db: &Connection, req: &Call, goal: &str, id: &str) -> Result<Value> {
    let doc = objectives::get(db, goal)?;
    let item = get(db, goal, id)?;
    version(
        req,
        item["version"].as_i64().ok_or_else(Error::unavailable)?,
    )?;
    if doc["intent"] != "active"
        || doc["review_required"] == true
        || doc["closure"] != "open"
        || !config::enabled(db)?
        || doc["input_revision"] != item["input_revision"]
        || item["work_item_id"].is_string()
    {
        return Err(conflict("target_not_current"));
    }
    Ok(item)
}

pub(super) fn materialize(db: &Connection, req: &Call, goal: &str, input: &str) -> Result<()> {
    let (raw, text, revision): (String, String, u64) = db
        .query_row(
            "SELECT json_extract(planning_json,'$.plan'),text,input_revision FROM zeek_hyper_inputs
         WHERE id=? AND objective_id=? AND json_extract(planning_json,'$.status')='proposed'",
            [input, goal],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)),
        )
        .optional()?
        .ok_or_else(|| conflict("no_plan"))?;
    let plan: Plan = serde_json::from_str(&raw)?;
    let claims = zeekagent_coordination::synthesis::allocate(&plan, revision, &text)
        .map_err(|e| invalid(&e.to_string()))?
        .orders;
    planning::materialize(db, req, goal, input, &plan, &claims)
}

fn resolve(db: &Connection, req: &Call, goal: &str) -> Result<Reply> {
    let lookup = req.operation == "resolveHyperTarget";
    let key = if lookup {
        field(&req.body, "resolution_id")?
    } else {
        path(req, "resolution_id")?
    };
    let mut item = guard(db, req, goal, key)?;
    if item["existing_task_required"] == true && item["workspace"].is_object() {
        return Err(conflict("select_existing_task"));
    }
    let v = req.version.ok_or_else(Error::unavailable)? + 1;
    let directory = directory::registered(db)?;
    let answer = field(&req.body, if lookup { "reference" } else { "text" })?.trim();
    let (found, selected) = if lookup {
        let matching = candidates(&directory, answer);
        let chosen = match matching.as_slice() {
            [only] if only.id == answer => Some((*only, "id")),
            [only] if normalized(&only.root_path) == normalized(answer) => Some((*only, "path")),
            _ => None,
        };
        item["workspace_reference"] = json!(answer);
        (matching, chosen)
    } else {
        let frozen: Vec<Workspace> = serde_json::from_value(item["candidates"].clone())?;
        let matching = frozen
            .iter()
            .map(|old| {
                directory
                    .iter()
                    .find(|v| v.id == old.id)
                    .filter(|&v| v == old)
                    .ok_or_else(|| conflict("workspace_choices_changed"))
            })
            .collect::<Result<Vec<_>>>()?;
        let selected = if let Ok(position) = answer.parse::<usize>() {
            position
                .checked_sub(1)
                .and_then(|idx| matching.get(idx).copied())
        } else {
            let keys = candidates(&directory, answer);
            match keys.as_slice() {
                [item] if matching.contains(item) => Some(*item),
                _ => None,
            }
        }
        .ok_or_else(|| invalid("select_candidate"))?;
        item["answer_text"] = json!(answer);
        (matching, Some((selected, "user_choice")))
    };
    item["version"] = json!(v);
    item["candidates"] = json!(found);
    item["workspace"] = json!(selected.map(|m| m.0));
    item["basis"] = json!(selected.map(|m| m.1));
    item["state"] = json!(if selected.is_some() {
        "registered"
    } else if found.is_empty() {
        "needs_reference"
    } else {
        "needs_choice"
    });
    if selected.is_some() && item["existing_task_required"] == true {
        item["state"] = json!("needs_choice");
        item["candidates"] = json!([]);
    }
    db.execute(
        "UPDATE zeek_hyper_targets SET detail_json=? WHERE id=?",
        params![item.to_string(), key],
    )?;
    notice(db, req, &item)?;
    if selected.is_some() {
        materialize(db, req, goal, field(&item, "source_input_id")?)?;
    }
    objectives::changed(db, req, goal)?;
    Ok(ok(get(db, goal, key)?).version(v))
}

pub(super) fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    let goal = path(req, "objective_id")?;
    visible(db, goal)?;
    if req.operation == "listHyperTargetResolutions" {
        return list(db, req, goal);
    }
    resolve(db, req, goal)
}
