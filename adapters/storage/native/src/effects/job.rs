//! A connection review is bound to a job, never to the entire server, session
//! or workspace. No transport runs until a fresh worker has consumed the
//! approval and durably recorded dispatch on its own lease.
use super::{Owner, Plan, approvals, conflict, database_generation, digest, register, start};
use crate::{Call, Error, Result, execution};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::time::{Duration, SystemTime};
use zeekagent_kernel::JobLease;
use zeekagent_security::{
    Authority, AuthorizedAction, Binding, Decision, Effect, HardLimit, PermissionLevel,
    ProposedAction, Targets,
};

pub(crate) enum Review {
    Pending(String),
    Denied,
    Reconciled,
    Ready(Box<Permit>),
}

pub(crate) struct Permit {
    approval: String,
    record: Value,
    grant: AuthorizedAction,
    proposal: ProposedAction,
}

fn changed() -> Error {
    conflict("The session, approved target or active worker changed before dispatch.")
}

fn text<'a>(data: &'a Value, name: &str) -> Result<&'a str> {
    data[name]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or_else(changed)
}

/// Only the exact, previously reviewed startup can be reconciled. Human
/// evidence records a past outcome and cannot confer a live transport.
pub(super) fn resolve_startup(
    db: &Connection,
    operation: &Value,
    status: &str,
    result: &Value,
) -> Result<Value> {
    let target = &operation["target"];
    let connection = text(target, "connection_id")?;
    let operation_id = text(operation, "id")?;
    let original = db.prepare_cached(
        "SELECT 1 FROM zeek_operations o JOIN zeek_jobs j ON j.id=o.job_id
         JOIN zeek_mcp_connections c ON c.job_id=j.id
         JOIN zeek_approvals a ON a.operation_id=o.id AND a.job_id=j.id
         WHERE o.id=?1 AND j.id=?2 AND c.id=?3 AND c.server_id=?4 AND c.session_id=?5
           AND o.logical_key='connect' AND o.status='unknown' AND o.run_id IS NULL AND o.claim_token IS NULL
           AND j.kind='mcp_connection' AND j.status='recovery_required'
           AND c.status IN ('failed','disconnected') AND c.id=json_extract(j.payload_json,'$.connection_id')
           AND a.status='approved' AND a.request_version+2=o.version
           AND json_extract(a.decision_json,'$.decision')='approve'
           AND json_extract(a.decision_json,'$.action_digest')=?6
           AND NOT EXISTS(SELECT 1 FROM zeek_history_jobs WHERE job_id=j.id AND held=1)",
    )?.exists(params![
        operation_id,
        text(operation, "job_id")?,
        connection,
        text(target, "server_id")?,
        text(target, "session_id")?,
        text(operation, "action_digest")?,
    ])?;
    if !original {
        return Err(changed());
    }
    if status == "not_started"
        && db
            .prepare_cached("SELECT 1 FROM zeek_mcp_launches WHERE operation_id=?")?
            .exists([operation_id])?
    {
        return Err(conflict("This MCP process already has a recorded launch."));
    }
    let expected = if status == "succeeded" {
        json!({"connection_id":connection,"status":"ready"})
    } else {
        Value::Null
    };
    if result != &expected {
        return Err(Error::new(
            422,
            "invalid_request",
            "The MCP startup result does not match the reviewed connection and outcome.",
        ));
    }
    Ok(expected)
}

pub(crate) fn authority(
    db: &Connection,
    req: &Call,
    lease: &JobLease,
    id: &str,
) -> Result<Authority> {
    Owner::Job(lease).validate(db, req, false)?;
    let data = &lease.payload;
    let session = lease.session_id.as_deref().ok_or_else(changed)?;
    let revision = execution::permission_revision(db, session)?;
    if lease.kind != "mcp_connection"
        || lease.run_id.is_some()
        || data["permission_revision"] != revision
        || data["session_id"] != session
        || data["workspace_id"] != json!(lease.workspace_id)
    {
        return Err(changed());
    }
    let permission:String=db.query_row("SELECT permission_level FROM zeek_sessions
        WHERE id=? AND workspace_id IS ? AND permission_revision=? AND deleted_at IS NULL AND archived_at IS NULL
        AND execution_mode=? AND working_copy_id IS ?",
        params![session,lease.workspace_id,revision,data["execution_context"]["mode"].as_str(),
            data["execution_context"]["working_copy_id"].as_str()],
        |r|r.get(0)).optional()?.ok_or_else(changed)?;
    let level: PermissionLevel = serde_json::from_value(json!(permission))?;
    // A workspace-less HTTP connection has no authority over any directory.
    let workspace = lease
        .workspace_id
        .clone()
        .unwrap_or_else(|| format!("session:{session}"));
    let automatic = if data["server"]["connection"]["transport"] == "stdio" {
        if lease.workspace_id.is_none()
            && (!data["container"].is_object()
                || data["server"]["connection"]["execution_mode"] != "isolated"
                || data["execution_context"]["mode"] != "isolated"
                || !data["execution_context"]["environment_id"].is_string())
        {
            return Err(changed());
        }
        let access = data["server"]["connection"]["workspace_access"]
            .as_str()
            .unwrap_or("workspace_readonly");
        let requested: PermissionLevel = serde_json::from_value(json!(access))?;
        if requested > level {
            return Err(changed());
        }
        requested
    } else {
        level
    };
    Ok(Authority {
        binding: Binding {
            workspace_id: workspace,
            session_id: session.into(),
            run_id: Owner::Job(lease).key(),
            operation_id: id.into(),
            database_generation: database_generation(&req.epoch)?,
            run_generation: lease.attempt.try_into().map_err(|_| changed())?,
            permission_revision: revision,
            lease_token: lease.token.clone(),
        },
        automatic,
        limits: vec![HardLimit {
            source: "connection".into(),
            permission: automatic,
            allowed_tools: None,
        }],
        expires_at: SystemTime::now()
            .checked_add(Duration::from_secs(60))
            .ok_or_else(changed)?,
    })
}

pub(crate) fn review(
    db: &Connection,
    req: &Call,
    lease: &JobLease,
    prepared: Option<ProposedAction>,
) -> Result<Review> {
    let actor = Owner::Job(lease);
    actor.validate(db, req, false)?;
    let body = &lease.payload;
    let revision = body["permission_revision"]
        .as_u64()
        .filter(|n| *n > 0)
        .ok_or_else(changed)?;
    let server = &body["server"];
    let stdio = server["connection"]["transport"] == "stdio";
    if prepared.is_some() != stdio {
        return Err(changed());
    }
    let mut target = json!({"connection_id":body["connection_id"],"server_id":server["id"],
            "workspace_id":body["workspace_id"],"session_id":body["session_id"]});
    if body["container"].is_object() {
        target["container"] = body["container"].clone();
        target["container"]["environment_id"] = body["execution_context"]["environment_id"].clone();
    }
    let operation = register(
        db,
        req,
        actor,
        Plan {
            key: "connect",
            invocation: None,
            action: json!({"kind":"mcp_connection","server":server,"high_risk":true,
            "permission_revision":revision,"session_id":body["session_id"],
            "credential_revision":body["credential_revision"],
            "request_digest":prepared.as_ref().map(|a|hex::encode(a.fingerprint))}),
            target,
            context: body["execution_context"].clone(),
            permission_epoch: revision,
        },
    )?;
    if operation["status"] == "succeeded"
        && operation["result"] == json!({"connection_id":body["connection_id"],"status":"ready"})
        && db
            .prepare_cached(
                "SELECT 1 FROM zeek_operation_resolutions WHERE operation_id=?
               AND json_extract(request_json,'$.outcome')='confirmed_succeeded'
               AND json_extract(request_json,'$.expected_version')+1=?
               AND json_extract(request_json,'$.action_digest')=?",
            )?
            .exists(params![
                text(&operation, "id")?,
                operation["version"].as_i64(),
                text(&operation, "action_digest")?
            ])?
    {
        return Ok(Review::Reconciled);
    }
    if operation["status"] != "not_started" {
        return Err(Error::outstanding());
    }
    let auth = authority(db, req, lease, text(&operation, "id")?)?;
    let fingerprint = digest(&json!({"action_digest":operation["action_digest"],
        "job_id":lease.job_id,"operation_id":operation["id"]}))?;
    let action = prepared.unwrap_or(ProposedAction {
        workspace_id: auth.binding.workspace_id.clone(),
        tool: "mcp_connection".into(),
        effect: Effect::Mcp {
            read_only: !stdio || auth.automatic == PermissionLevel::WorkspaceReadonly,
            target_authorized: false,
        },
        targets: if stdio {
            Targets::AllInside
        } else {
            Targets::None
        },
        high_risk: true,
        fingerprint: hex::decode(&fingerprint[7..])
            .map_err(|_| changed())?
            .try_into()
            .map_err(|_| changed())?,
    });
    if !action.high_risk
        || action.tool != "mcp_connection"
        || action.workspace_id != auth.binding.workspace_id
        || !matches!(
            action.effect,
            Effect::Mcp {
                target_authorized: false,
                ..
            }
        )
    {
        return Err(changed());
    }
    let Decision::Ask(challenge) = auth.decide(&action) else {
        return Ok(Review::Denied);
    };
    let token = match approvals::authorization_for(db, req, actor, &operation, true, false)? {
        approvals::Authorization::Pending(id) => return Ok(Review::Pending(id)),
        approvals::Authorization::Once(id) => id,
        _ => return Ok(Review::Denied),
    };
    let grant = challenge
        .approve_once(&auth.binding, action.fingerprint)
        .map_err(|_| changed())?;
    Ok(Review::Ready(Box::new(Permit {
        approval: token,
        record: operation,
        grant,
        proposal: action,
    })))
}

impl Permit {
    pub(crate) fn start(
        self,
        db: &Connection,
        req: &Call,
        lease: &JobLease,
    ) -> Result<(Value, Option<AuthorizedAction>)> {
        let actor = Owner::Job(lease);
        let current = authority(db, req, lease, text(&self.record, "id")?)?;
        if !matches!(approvals::authorization_for(db,req,actor,&self.record,true,false)?,
            approvals::Authorization::Once(id) if id==self.approval)
        {
            return Err(changed());
        }
        let grant = if lease.payload["server"]["connection"]["transport"] == "stdio" {
            self.grant
                .check_proposal(&self.proposal)
                .map_err(|_| changed())?;
            Some(self.grant)
        } else {
            self.grant
                .consume(&current, &self.proposal)
                .map_err(|_| changed())?;
            None
        };
        Ok((start(db, req, actor, &self.record)?, grant))
    }
}

#[cfg(windows)]
pub(crate) fn git_grant(
    db: &Connection,
    req: &Call,
    lease: &JobLease,
    record: &Value,
    authority: &Authority,
    proposal: &ProposedAction,
) -> Result<Option<AuthorizedAction>> {
    let owner = Owner::Job(lease);
    owner.validate(db, req, false)?;
    if proposal.effect
        != (Effect::Git {
            read_only: false,
            explicit_instruction: true,
        })
        || lease.kind != "git"
        || record["normalized_action"]["kind"] != "git"
        || record["normalized_action"]["tool"] != proposal.tool
        || record["normalized_action"]["request_digest"] != hex::encode(proposal.fingerprint)
        || record["id"] != authority.binding.operation_id
        || record["status"] != "not_started"
        || proposal.workspace_id != authority.binding.workspace_id
    {
        return Err(changed());
    }
    let grant = match authority.decide(proposal) {
        Decision::Allow(value) => value,
        Decision::Ask(challenge) if challenge.high_risk() => {
            match approvals::authorization_for(db, req, owner, record, true, false)? {
                approvals::Authorization::Pending(id) => {
                    execution::wait_job_approval(db, req, lease, &[id])?;
                    return Ok(None);
                }
                approvals::Authorization::Once(_) => challenge
                    .approve_once(&authority.binding, proposal.fingerprint)
                    .map_err(|_| changed())?,
                _ => return Err(changed()),
            }
        }
        _ => {
            return Err(Error::new(
                403,
                "permission_denied",
                "This Git operation is outside its authority.",
            ));
        }
    };
    start(db, req, owner, record)?;
    Ok(Some(grant))
}
