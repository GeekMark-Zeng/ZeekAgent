//! Approval belongs to one request version. Scope grants require an exact
//! target and context and are revalidated on every use, including ancestors.
use super::{catalog::current, conflict, get, ledger::transaction};
use crate::{
    Call, Error, Reply, Result, emit,
    execution::{self, Lease},
    new_id,
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::collections::HashSet;

pub(super) enum Authorization {
    Pending(String),
    Once(String),
    Grant(String),
    Denied,
}

fn changed() -> Error {
    conflict("The approval or the original operation is no longer current.")
}
fn version() -> Error {
    Error::new(412, "version_conflict", "The decision version changed.")
}
fn value<'a>(obj: &'a Value, key: &str) -> Result<&'a str> {
    obj[key].as_str().ok_or_else(changed)
}

fn expired(req: &Call, item: &Value) -> bool {
    let Some(raw) = item["expires_at"].as_str() else {
        return false;
    };
    let date =
        |s: &str| time::OffsetDateTime::parse(s, &time::format_description::well_known::Rfc3339);
    !matches!((date(raw),date(&req.now)),(Ok(expires),Ok(now)) if expires>now)
}

pub(crate) fn active(db: &Connection, req: &Call, id: &str) -> Result<bool> {
    let mut seen = HashSet::new();
    let mut next = Some(id.to_string());
    while let Some(current_id) = next {
        if !seen.insert(current_id.clone()) {
            return Ok(false);
        }
        let raw:Option<String>=db.prepare_cached(
            "SELECT snapshot_json FROM zeek_grants WHERE id=? AND json_extract(snapshot_json,'$.id')=id
             AND json_extract(snapshot_json,'$.version')=version AND json_extract(snapshot_json,'$.source_grant_id') IS source_grant_id"
        )?.query_row([&current_id],|r|r.get(0)).optional()?;
        let Some(raw) = raw else { return Ok(false) };
        let doc: Value = serde_json::from_str(&raw)?;
        if !doc["revoked_at"].is_null() || expired(req, &doc) {
            return Ok(false);
        }
        next = doc["source_grant_id"].as_str().map(str::to_owned);
    }
    Ok(true)
}

fn event(db: &Connection, req: &Call, op: &Value, record: &Value, kind: &str) -> Result<()> {
    let scope = if let Some(run) = op["run_id"].as_str() {
        db.query_row(
            "SELECT session_id,turn_id FROM zeek_runs WHERE id=?",
            [run],
            |r| {
                Ok(
                    json!({"session_id":r.get::<_,String>(0)?,"turn_id":r.get::<_,String>(1)?,
                "run_id":run,"generation":op["generation"]}),
                )
            },
        )?
    } else {
        json!({"job_id":op["job_id"]})
    };
    emit(
        db,
        req,
        kind,
        json!({"approval_id":record["id"],"request_version":record["request_version"],
        "operation_id":op["id"],"action_digest":op["action_digest"],"status":record["status"]}),
        scope,
    )?;
    Ok(())
}

pub(super) fn matches_request(op: &Value, approval: &Value) -> bool {
    op["status"] == "not_started"
        && op["id"] == approval["operation_id"]
        && op["version"] == approval["request_version"]
        && [
            "action_digest",
            "normalized_action",
            "target",
            "run_id",
            "job_id",
            "generation",
        ]
        .iter()
        .all(|field| op[*field] == approval[*field])
}

pub(super) fn authorization(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    op: &Value,
    high_risk: bool,
    reusable: bool,
) -> Result<Authorization> {
    authorization_for(db, req, super::Owner::Run(lease), op, high_risk, reusable)
}

pub(super) fn authorization_for(
    db: &Connection,
    req: &Call,
    owner: super::Owner<'_>,
    op: &Value,
    high_risk: bool,
    reusable: bool,
) -> Result<Authorization> {
    request(db, req, owner, op, high_risk, reusable, None)
}

pub(super) fn request(
    db: &Connection,
    req: &Call,
    owner: super::Owner<'_>,
    op: &Value,
    high_risk: bool,
    reusable: bool,
    review: Option<&super::ReviewedCall>,
) -> Result<Authorization> {
    if op["run_id"] != json!(owner.run())
        || op["job_id"] != json!(owner.job())
        || op["generation"] != json!(owner.generation())
    {
        return Err(changed());
    }
    let raw:Option<(String,Option<String>)>=db.prepare_cached(
        "SELECT snapshot_json,decision_json FROM zeek_approvals
         WHERE operation_id=? AND request_version=? AND status=json_extract(snapshot_json,'$.status')"
    )?.query_row(params![value(op,"id")?,op["version"].as_i64()],|r|Ok((r.get(0)?,r.get(1)?))).optional()?;
    if let Some((raw, decision)) = raw {
        let doc: Value = serde_json::from_str(&raw)?;
        if !matches_request(op, &doc) || doc["high_risk"] != high_risk || expired(req, &doc) {
            return Ok(Authorization::Denied);
        }
        let id = value(&doc, "id")?.into();
        if doc["status"] == "pending" && decision.is_none() {
            return Ok(Authorization::Pending(id));
        }
        if doc["status"] == "approved"
            && let Some(data) = decision
        {
            let data: Value = serde_json::from_str(&data)?;
            if data["decision"] == "approve" && data["action_digest"] == op["action_digest"] {
                return Ok(Authorization::Once(id));
            }
        }
        return Ok(Authorization::Denied);
    }
    let mut scopes = vec!["none"];
    if !high_risk && reusable && owner.run().is_some() {
        scopes.push("session");
        if owner.workspace().is_some() {
            scopes.push("workspace");
        }
        scopes.push("user");
        let mut stmt = db.prepare_cached(
            "SELECT id FROM zeek_grants WHERE fingerprint=?1 AND (
            (scope='session' AND scope_id=?2) OR (scope='workspace' AND scope_id=?3)
            OR (scope='user' AND scope_id='user')) ORDER BY id",
        )?;
        let rows = stmt.query_map(
            params![
                value(op, "action_digest")?,
                owner.session(),
                owner.workspace()
            ],
            |r| r.get::<_, String>(0),
        )?;
        for row in rows {
            let grant = row?;
            let doc = current(db, "grant", &grant)?;
            if doc["target"] == op["target"]
                && doc["fingerprint"] == op["action_digest"]
                && doc["execution_context"] == op["execution_context"]
                && active(db, req, &grant)?
            {
                return Ok(Authorization::Grant(grant));
            }
        }
    }
    let id = new_id("approval");
    let mut record = json!({
        "id":id,"version":1,"created_at":req.now,"updated_at":req.now,"operation_id":op["id"],
        "run_id":owner.run(),"job_id":owner.job(),"generation":owner.generation(),"request_version":op["version"],
        "action_digest":op["action_digest"],"normalized_action":op["normalized_action"],"target":op["target"],
        "high_risk":high_risk,"allowed_decisions":["approve","reject"],"allowed_grant_scopes":scopes,
        "status":"pending","expires_at":null
    });
    if let Some(call) = review {
        call.offer(op, &mut record)?;
    } else {
        super::edits::offer(db, op, &mut record)?;
    }
    db.execute("INSERT INTO zeek_approvals(id,version,operation_id,request_version,run_id,job_id,status,snapshot_json)
        VALUES(?,1,?,?,?,?,'pending',?)",params![id,value(op,"id")?,op["version"].as_i64(),
            owner.run(),owner.job(),record.to_string()])?;
    event(db, req, op, &record, "approval.request")?;
    Ok(Authorization::Pending(id))
}

fn grant(db: &Connection, req: &Call, op: &Value, scope: &str) -> Result<String> {
    let owner = match scope {
        "user" => "user".to_owned(),
        "session" | "workspace" => {
            let ids: (String, Option<String>) = db.query_row(
                "SELECT r.session_id,s.workspace_id
                FROM zeek_runs r JOIN zeek_sessions s ON r.session_id=s.id WHERE r.id=?",
                [value(op, "run_id")?],
                |r| Ok((r.get(0)?, r.get(1)?)),
            )?;
            if scope == "session" {
                ids.0
            } else {
                ids.1.ok_or_else(changed)?
            }
        }
        _ => return Err(changed()),
    };
    let id = new_id("grant");
    let doc = json!({"id":id,"version":1,"created_at":req.now,"updated_at":req.now,"scope":scope,
        "scope_id":owner,"fingerprint":op["action_digest"],"target":op["target"],"execution_context":op["execution_context"],
        "source_grant_id":null,"revoked_at":null,"expires_at":null});
    db.execute("INSERT INTO zeek_grants(id,version,scope,scope_id,fingerprint,snapshot_json) VALUES(?,1,?,?,?,?)",
        params![id,scope,owner,value(op,"action_digest")?,doc.to_string()])?;
    Ok(id)
}

pub(super) fn decide(db: &Connection, req: &Call) -> Result<Reply> {
    transaction(db, req)?;
    let id = req.parameter("approval_id").ok_or_else(Error::missing)?;
    let mut doc = current(db, "approval", id)?;
    let expected = doc["version"].as_i64().ok_or_else(changed)?;
    // The entity tag follows the approval record. The request version
    // follows the sequence of reviewed proposals. Restored v1 clients sent
    // the renewed entity version in both fields.
    if req.version != Some(expected)
        || req.body["expected_version"] != doc["request_version"]
            && !(expected > 1 && req.body["expected_version"] == expected)
    {
        return Err(version());
    }
    let op = get(db, value(&doc, "operation_id")?)?;
    if doc["status"] != "pending"
        || !matches_request(&op, &doc)
        || expired(req, &doc)
        || req.body["action_digest"] != op["action_digest"]
    {
        return Err(changed());
    }
    let decision = value(&req.body, "decision")?;
    let scope = req.body["grant_scope"].as_str().unwrap_or("none");
    let allowed = doc["allowed_grant_scopes"].as_array().ok_or_else(changed)?;
    if decision == "edit" {
        super::edits::validate(&doc, &req.body)?;
    }
    if !matches!(decision, "approve" | "reject" | "edit")
        || !doc["allowed_decisions"]
            .as_array()
            .is_some_and(|choices| choices.iter().any(|item| item == decision))
        || decision != "edit" && !req.body["edited_args"].is_null()
        || !allowed.contains(&json!(scope))
        || (scope != "none" && (decision != "approve" || doc["high_risk"] == true))
    {
        return Err(Error::new(
            422,
            "invalid_request",
            "The requested decision or scope is unavailable.",
        ));
    }
    if let Some(run) = op["run_id"].as_str() {
        let session:String=db.prepare_cached("SELECT session_id FROM zeek_runs WHERE id=?1 AND generation=?2
            AND status='waiting_approval' AND EXISTS(SELECT 1 FROM json_each(snapshot_json,'$.pending_approval_ids')
                WHERE value=?3)")?.query_row(params![run,op["generation"].as_i64(),id],|r|r.get(0)).optional()?.ok_or_else(changed)?;
        if decision != "reject"
            && op["permission_epoch"]
                .as_u64()
                .is_some_and(|v| execution::permission_revision(db, &session).ok() != Some(v))
        {
            return Err(changed());
        }
    }
    let state = match decision {
        "approve" => "approved",
        "edit" => "superseded",
        _ => "rejected",
    };
    doc["version"] = json!(expected + 1);
    doc["updated_at"] = json!(req.now);
    doc["status"] = json!(state);
    let grant_id = (scope != "none")
        .then(|| grant(db, req, &op, scope))
        .transpose()?;
    let mut resolved = req.body.clone();
    // A confirmed request must follow its own grant even when another grant
    // for the same destination exists. Never trust a caller-provided id.
    if op["normalized_action"]["kind"] == "container_network" {
        resolved["issued_grant_id"] = json!(grant_id);
    }
    if db.execute(
        "UPDATE zeek_approvals SET version=version+1,status=?,snapshot_json=?,decision_json=?
        WHERE id=? AND version=? AND status='pending' AND decision_json IS NULL",
        params![state, doc.to_string(), resolved.to_string(), id, expected],
    )? != 1
    {
        return Err(changed());
    }
    event(db, req, &op, &doc, "approval.resolved")?;
    let resume = if let Some(run) = op["run_id"].as_str() {
        execution::resume_approved(db, req, run)?;
        db.prepare_cached(
            "SELECT 1 FROM zeek_run_continuations WHERE run_id=? AND status='queued'",
        )?
        .exists([run])?
    } else {
        let job = value(&op, "job_id")?;
        execution::resume_approved_job(db, req, job)?;
        db.prepare_cached("SELECT 1 FROM zeek_jobs WHERE id=? AND status='queued'")?
            .exists([job])?
    };
    Ok(Reply::json(
        200,
        json!({"approval":doc,"grant_id":grant_id,"new_approval_id":null,"resume_queued":resume}),
    )
    .version(expected + 1))
}

pub(super) fn revoke(db: &Connection, req: &Call) -> Result<Reply> {
    transaction(db, req)?;
    let id = req.parameter("grant_id").ok_or_else(Error::missing)?;
    let mut doc = current(db, "grant", id)?;
    let expected = doc["version"].as_i64().ok_or_else(changed)?;
    if req.version != Some(expected) {
        return Err(version());
    }
    if doc["revoked_at"].is_null() {
        doc["revoked_at"] = json!(req.now);
        doc["updated_at"] = json!(req.now);
        doc["version"] = json!(expected + 1);
        if db.execute(
            "UPDATE zeek_grants SET version=version+1,snapshot_json=? WHERE id=? AND version=?",
            params![doc.to_string(), id, expected],
        )? != 1
        {
            return Err(version());
        }
    }
    Ok(Reply::empty(204))
}
