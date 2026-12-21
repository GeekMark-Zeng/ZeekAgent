//! Historic descriptors are for local review, never live authorizations.
//! The source owner's archival rows remain in the authenticated history.
use super::*;

fn legacy_rule(db: &Connection, row: Value) -> Result<()> {
    let id = field(&row, "id")?;
    let goal = field(&row, "objective_id")?;
    let input = field(&row, "input_id")?;
    let status = field(&row, "status")?;
    let old = unsigned(&row, "version")?;
    let from = field(&row, "producer_workspace_id")?;
    let to = field(&row, "recipient_workspace_id")?;
    if !matches!(status,"active"|"revoked"|"review_required"|"superseded")
        ||old==0||from==to||!db.prepare_cached(
            "SELECT 1 FROM zeek_hyper_inputs WHERE objective_id=? AND id=? AND issuer_kind='user'"
        )?.exists([goal,input])?{
        return Err(invalid("invalid_historical_rule"));
    }
    let next = if status == "active" {
        "review_required"
    } else {
        status
    };
    db.execute(
        "UPDATE zeek_hyper_inputs SET request_json=json_set(request_json,
        '$.legacy_file_rules',json('true')) WHERE id=?",
        [input],
    )?;
    let version = old
        .checked_add(u64::from(next != status))
        .ok_or_else(Error::unavailable)?;
    db.execute("INSERT INTO zeek_hyper_file_rules(id,version,objective_id,input_id,ordinal,producer_workspace_id,
        recipient_workspace_id,path,required_result,status,origin_epoch,created_at,updated_at)
        VALUES(?,?,?,?,?,?,?,?,?,?,'legacy',?,?)",
        params![id,version,goal,input,unsigned(&row,"ordinal")?,from,to,field(&row,"path")?,
            row["required_result"].as_str(),next,field(&row,"created_at")?,field(&row,"updated_at")?])?;
    Ok(())
}

fn decode(value: &Value) -> Result<Value> {
    match value {
        Value::String(s) => Ok(serde_json::from_str(s)?),
        _ => Ok(value.clone()),
    }
}

fn legacy_inquiry(db: &Connection, row: Value) -> Result<()> {
    let goal = field(&row, "objective_id")?;
    let id = field(&row, "id")?;
    let input = row["input_id"].as_str();
    let kind = field(&row, "kind")?;
    let snapshot = decode(&row["snapshot"])?;
    if let Some(key) = input
        && !db
            .prepare_cached("SELECT 1 FROM zeek_hyper_inputs WHERE objective_id=? AND id=?")?
            .exists([goal, key])?
    {
        return Err(invalid("invalid_historical_inquiry"));
    }
    let mut receipt = json!({"id":id,"kind":kind,"snapshot":snapshot,"status":"recorded"});
    if kind == "review" {
        receipt["status"] = json!("blocked");
        receipt["reason"] = json!("recovery_review_required");
        if let Some(reference) = decode(&row["model_snapshot"])?["model_ref"].as_str() {
            receipt["model_ref"] = json!(reference);
        }
    }
    crate::configuration::validate_api("HyperInquiryReceipt", &receipt)?;
    db.execute(
        "INSERT INTO zeek_hyper_report_reviews(id,objective_id,input_id,snapshot_json,digest)
        VALUES(?,?,?,?,?)",
        params![id, goal, input, receipt.to_string(), digest(&receipt)],
    )?;
    Ok(())
}

pub(crate) fn import_history(db: &Connection) -> Result<Vec<String>> {
    crate::history::retained(db, "zeek_hyper_file_rules", |row| legacy_rule(db, row))?;
    crate::history::retained(db, "zeek_hyper_inquiries", |row| legacy_inquiry(db, row))?;
    crate::history::retained(db, "zeek_hyper_handoff_reads", |row| {
        db.execute(
            "INSERT INTO zeek_hyper_retained_reads(session_id,turn_id,context_epoch)
            SELECT s.id,?2,s.context_epoch FROM zeek_sessions s WHERE s.id=?1
            ON CONFLICT(session_id,context_epoch,turn_id) DO NOTHING",
            [field(&row, "session_id")?, field(&row, "turn_id")?],
        )?;
        Ok(())
    })?;
    Ok(Vec::new())
}
