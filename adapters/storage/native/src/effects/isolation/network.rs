//! Each destination has its own immutable authorization. A host/port pair
//! with private address access is never covered by a remembered public grant.
use super::*;
use crate::effects::{Owner, Plan as EffectPlan, approvals, get, register};
use rusqlite::{OptionalExtension, params};

fn action(target: &Target) -> Value {
    json!({"kind":"container_network","destination":target})
}

fn location(target: &Target) -> Value {
    json!({"purpose":"container_egress","host":target.host,"port":target.port,
           "allow_private":target.allow_private})
}

fn context(lease: &Lease) -> Value {
    json!({"mode":"isolated","working_copy_id":lease.working_copy_id,
           "sandbox_digest":lease.configuration["sandbox_digest"]})
}

pub(super) fn request(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    dispatch: &Dispatch<'_>,
    destinations: &[Target],
    command: &mut Value,
) -> Result<Option<Admission>> {
    // Keep the reusable destination separate from this single command's
    // immutable identity. The parent has no permit until every host is approved.
    let intent_key = format!("{}/network/request", dispatch.key);
    let prior = crate::effects::registered(db, Owner::Run(lease), &intent_key)?;
    if !destinations.is_empty() || prior.is_some() {
        let action =
            json!({"kind":"container_network_request","request_digest":command["request_digest"]});
        if let Some(item) = &prior
            && (item["normalized_action"] != action
                || item["execution_context"] != dispatch.context
                || item["target"] != dispatch.target)
        {
            return Ok(Some(Admission::Denied(
                "The command or its inputs changed during network approval. No command ran.".into(),
            )));
        }
        let intent = register(
            db,
            req,
            Owner::Run(lease),
            EffectPlan {
                key: &intent_key,
                invocation: Some(dispatch.invocation),
                action,
                target: dispatch.target.clone(),
                context: dispatch.context.clone(),
                permission_epoch: dispatch.permission_revision,
            },
        )?;
        if intent["status"] != "not_started" {
            return Err(denied());
        }
        command["network_request"] = intent["id"].clone();
    }
    let mut bindings = Vec::new();
    for target in destinations {
        let key = format!("{}/network/{}", dispatch.key, digest(&json!(target))?);
        let op = register(
            db,
            req,
            Owner::Run(lease),
            EffectPlan {
                key: &key,
                invocation: Some(dispatch.invocation),
                action: action(target),
                target: location(target),
                context: context(lease),
                permission_epoch: dispatch.permission_revision,
            },
        )?;
        let decision = approvals::authorization(
            db,
            req,
            lease,
            &op,
            target.allow_private,
            !target.allow_private,
        )?;
        let id = required(&op, "id")?;
        match decision {
            approvals::Authorization::Pending(ticket) => {
                return Ok(Some(Admission::Waiting(ticket)));
            }
            approvals::Authorization::Denied => {
                return Ok(Some(Admission::Denied(
                    "The destination was not approved. The command did not run.".into(),
                )));
            }
            approvals::Authorization::Once(ticket) => {
                let grant:Option<String>=db.query_row(
                    "SELECT json_extract(decision_json,'$.issued_grant_id') FROM zeek_approvals WHERE id=?",
                    [&ticket], |row|row.get(0)
                )?;
                if let Some(grant) = &grant
                    && !approvals::active(db, req, grant)?
                {
                    return Ok(Some(Admission::Denied(
                        "The approved network grant was withdrawn. No command ran.".into(),
                    )));
                }
                bindings.push(json!({"operation":id,"approval":ticket,"grant":grant}))
            }
            approvals::Authorization::Grant(grant) if !target.allow_private => {
                bindings.push(json!({"operation":id,"grant":grant}))
            }
            _ => return Err(denied()),
        }
    }
    command["network_authorizations"] = Value::Array(bindings);
    Ok(None)
}

pub(super) fn verify(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    op: &Value,
    targets: &[Target],
) -> Result<()> {
    if !targets.is_empty() {
        let intent = get(db, required(&op["normalized_action"], "network_request")?)?;
        if intent["status"] != "not_started"
            || intent["normalized_action"]["kind"] != "container_network_request"
            || intent["normalized_action"]["request_digest"]
                != op["normalized_action"]["request_digest"]
            || [
                "target",
                "execution_context",
                "invocation_id",
                "run_id",
                "generation",
                "permission_epoch",
            ]
            .iter()
            .any(|key| intent[*key] != op[*key])
        {
            return Err(denied());
        }
    }
    let bindings = op["normalized_action"]["network_authorizations"]
        .as_array()
        .ok_or_else(denied)?;
    if bindings.len() != targets.len() {
        return Err(denied());
    }
    for (target, binding) in targets.iter().zip(bindings) {
        let retained = get(db, required(binding, "operation")?)?;
        if retained["run_id"] != op["run_id"]
            || retained["generation"] != op["generation"]
            || retained["invocation_id"] != op["invocation_id"]
            || retained["permission_epoch"] != op["permission_epoch"]
            || retained["status"] != "not_started"
            || retained["normalized_action"] != action(target)
            || retained["target"] != location(target)
            || retained["execution_context"] != context(lease)
        {
            return Err(denied());
        }
        if let Some(id) = binding["approval"].as_str() {
            let row:Option<(String,String)>=db.prepare_cached(
                "SELECT snapshot_json,decision_json FROM zeek_approvals WHERE id=? AND status='approved'
                 AND request_version=? AND operation_id=? AND run_id=? AND decision_json IS NOT NULL"
            )?.query_row(params![id,retained["version"].as_i64(),retained["id"].as_str(),lease.run_id],
                |r| Ok((r.get(0)?,r.get(1)?))).optional()?;
            let (doc, decision) = row.ok_or_else(denied)?;
            let ticket: Value = serde_json::from_str(&doc)?;
            let accepted: Value = serde_json::from_str(&decision)?;
            if !approvals::matches_request(&retained, &ticket)
                || ticket["id"] != id
                || ticket["status"] != "approved"
                || ticket["high_risk"] != target.allow_private
                || !ticket["expires_at"].is_null()
                || accepted["issued_grant_id"] != binding["grant"]
                || accepted["decision"] != "approve"
                || accepted["action_digest"] != retained["action_digest"]
            {
                return Err(denied());
            }
            if accepted["grant_scope"].as_str().unwrap_or("none") == "none" {
                continue;
            }
        }
        if target.allow_private {
            return Err(denied());
        }
        let grant = required(binding, "grant")?;
        let raw: Option<String> = db
            .prepare_cached(
                "SELECT snapshot_json FROM zeek_grants WHERE fingerprint=?1 AND id=?2
               AND ((scope='session' AND scope_id=?3) OR (scope='workspace' AND scope_id=?4)
                OR (scope='user' AND scope_id='user'))",
            )?
            .query_row(
                params![
                    retained["action_digest"].as_str(),
                    grant,
                    lease.session_id,
                    lease.workspace_id
                ],
                |r| r.get(0),
            )
            .optional()?;
        let data: Value = serde_json::from_str(&raw.ok_or_else(denied)?)?;
        if data["id"] != grant
            || data["fingerprint"] != retained["action_digest"]
            || data["target"] != retained["target"]
            || data["execution_context"] != retained["execution_context"]
            || !approvals::active(db, req, grant)?
        {
            return Err(denied());
        }
    }
    Ok(())
}
