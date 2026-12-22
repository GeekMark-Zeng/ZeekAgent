//! A directory identified by the original user takes precedence over a
//! same-name alias. Late completion never replaces a newer user selection.
use super::*;
use zeekagent_coordination::directory::normalized;

pub(in crate::hyper) fn candidate(
    db: &Connection,
    input: &str,
    key: Option<&str>,
    single: bool,
) -> Result<Option<Value>> {
    let prepared:Option<String>=db.prepare_cached(
        "SELECT json_extract(request_json,'$.directory_proposal') FROM zeek_hyper_inputs WHERE id=?")?
        .query_row([input],|r|r.get(0))?;
    let Some(raw) = prepared else { return Ok(None) };
    let data: Value = serde_json::from_str(&raw)?;
    let request = field(&data["request"], "root_path")?;
    let target = field(&data["binding"], "path")?;
    if key.is_none() && !single
        || key.is_some_and(|s| {
            normalized(s) != normalized(target) && normalized(s) != normalized(request)
        })
    {
        return Ok(None);
    }
    Ok(Some(data))
}

pub(in crate::hyper) fn attach(
    db: &Connection,
    req: &Call,
    target: &Value,
    mut proposal: Value,
) -> Result<()> {
    if target["state"] == "registered" || target["existing_task_required"] == true {
        return Ok(());
    }
    let input = field(target, "source_input_id")?;
    proposal["scope"] = source(db, &req.epoch, input, &proposal["request"])?;
    proposal["resolution"] = copy(target, &["id", "version", "workspace_reference", "state"]);
    queue(db, req, &proposal)?;
    Ok(())
}

pub(super) fn valid(db: &Connection, job: &Value) -> Result<Option<Value>> {
    let expected = &job["resolution"];
    if expected.is_null() {
        return Ok(None);
    }
    let current = targets::get(
        db,
        field(&job["scope"], "objective_id")?,
        field(expected, "id")?,
    )?;
    if current["version"] != expected["version"]
        || current["source_input_id"] != job["scope"]["source_input_id"]
        || current["workspace_reference"] != expected["workspace_reference"]
        || !current["work_item_id"].is_null()
        || current["state"] != expected["state"]
        || current["existing_task_required"] == true
    {
        return Err(conflict("target_changed"));
    }
    Ok(Some(current))
}

pub(super) fn complete(db: &Connection, req: &Call, job: &Value, workspace: &str) -> Result<()> {
    let Some(mut target) = valid(db, job)? else {
        return Ok(());
    };
    let item = directory::registered(db)?
        .into_iter()
        .find(|w| w.id == workspace)
        .ok_or_else(denied)?;
    if normalized(&item.root_path) != normalized(field(&job["binding"], "path")?) {
        return Err(denied());
    }
    target["workspace"] = json!(item);
    target["candidates"] = json!([item]);
    target["state"] = json!("registered");
    target["basis"] = json!("path");
    target["version"] = json!(target["version"].as_i64().ok_or_else(denied)? + 1);
    db.execute(
        "UPDATE zeek_hyper_targets SET detail_json=? WHERE id=?",
        params![target.to_string(), field(&target, "id")?],
    )?;
    targets::notice(db, req, &target)?;
    targets::materialize(
        db,
        req,
        field(&target, "objective_id")?,
        field(&target, "source_input_id")?,
    )
}
