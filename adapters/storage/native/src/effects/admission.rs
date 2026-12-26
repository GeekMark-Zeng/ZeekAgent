//! Resolve a prepared adapter request to a single-use grant under a live run lease.
use super::{Owner, Plan, approvals, conflict, database_generation, external, host, start};
use crate::{
    Call, Error, Result,
    execution::{self, AttemptSpec, Lease},
};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use std::time::{Duration, SystemTime};
use zeekagent_security::{
    Authority, AuthorizedAction, Binding, Decision, Effect, HardLimit, PermissionLevel,
    ProposedAction,
};

/// Only an adapter with a concrete, prepared operation may supply this.
pub struct Dispatch<'a> {
    pub key: &'a str,
    /// Public provider call ID and alias. Internal probes are not model calls.
    pub public_call: Option<(&'a str, &'a str)>,
    pub invocation: &'a str,
    pub proposal: &'a ProposedAction,
    pub arguments: Value,
    pub target: Value,
    pub context: Value,
    pub permission_revision: u64,
    pub read_only: bool,
    pub reusable: bool,
}

pub struct Admitted {
    pub grant: AuthorizedAction,
    pub operation: Value,
    pub attempt_id: String,
}

pub enum Admission {
    Granted(Box<Admitted>),
    Waiting(String),
    Denied(String),
}

fn changed() -> Error {
    conflict("The current execution no longer authorizes the prepared action.")
}

/// Network operations may originate in a conversation with no workspace.
/// Neither the approval nor this internal subject represents a file capability.
pub(super) fn subject(db: &Connection, lease: &Lease, tool: &str) -> Result<String> {
    if let Some(id) = &lease.workspace_id {
        return Ok(id.clone());
    }
    if !matches!(tool, "web_fetch" | "web_search") {
        return Err(changed());
    }
    session_subject(db, lease)
}

pub(super) fn session_subject(db: &Connection, lease: &Lease) -> Result<String> {
    if lease.workspace_id.is_some()
        || lease.working_copy_id.is_some()
        || !lease.configuration["workspace_id"].is_null()
        || !lease.configuration["working_copy_id"].is_null()
    {
        return Err(changed());
    }
    let scope = format!("session:{}", lease.session_id);
    if !db
        .prepare_cached(
            "SELECT 1 FROM zeek_sessions WHERE id=? AND workspace_id IS NULL
        AND working_copy_id IS NULL AND deleted_at IS NULL AND archived_at IS NULL
        AND NOT EXISTS(SELECT 1 FROM zeek_workspaces WHERE id=?)",
        )?
        .exists(params![lease.session_id, scope])?
    {
        return Err(changed());
    }
    Ok(scope)
}

fn issue(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    op: &Value,
    revision: u64,
    read_only: bool,
) -> Result<Authority> {
    let id = op["id"].as_str().ok_or_else(changed)?;
    let file = external::recorded(op);
    let workspace = match &lease.workspace_id {
        Some(id) => id.clone(),
        None => {
            let tool = op["normalized_action"]["adapter"]
                .as_str()
                .ok_or_else(changed)?;
            if file {
                external::subject(db, lease, tool)?
            } else if matches!(
                op["normalized_action"]["kind"].as_str(),
                Some("mcp_tool" | "mcp_round")
            ) {
                super::mcp::subject(db, lease, tool)?
            } else {
                subject(db, lease, tool)?
            }
        }
    };
    let automatic = execution::effective_permission(db, req, lease)?;
    if execution::permission_revision(db, &lease.session_id)? != revision {
        return Err(changed());
    }
    let host = host::recorded(op);
    if host {
        host::current(db, lease, op)?;
    }
    // A separately checked main-agent request can prompt for one external
    // effect. This never raises the automatic session or mandate permission.
    let limit = if (file || host) && automatic == PermissionLevel::WorkspaceFull {
        PermissionLevel::Full
    } else {
        automatic
    };
    let mut limits = vec![HardLimit {
        source: "run".into(),
        permission: limit,
        allowed_tools: None,
    }];
    if let Some(limit) = lease.run.get("execution_limit").filter(|v| !v.is_null()) {
        limits.push(HardLimit {
            source: "mandate".into(),
            permission: serde_json::from_value(limit["permission_level"].clone())?,
            allowed_tools: None,
        });
    }
    if read_only {
        limits.push(HardLimit {
            source: "read_only_actor".into(),
            permission: PermissionLevel::WorkspaceReadonly,
            allowed_tools: None,
        });
    }
    Ok(Authority {
        binding: Binding {
            session_id: lease.session_id.clone(),
            run_id: lease.run_id.clone(),
            operation_id: id.into(),
            workspace_id: workspace,
            lease_token: lease.token.clone(),
            permission_revision: revision,
            database_generation: database_generation(&req.epoch)?,
            run_generation: lease.generation.try_into().map_err(|_| changed())?,
        },
        automatic,
        limits,
        expires_at: SystemTime::now()
            .checked_add(Duration::from_secs(60))
            .ok_or_else(changed)?,
    })
}

/// A successful admission cannot outlive a revocation or a lease handoff.
/// Call inside a fresh read or write transaction immediately before each effect.
pub fn authority(db: &Connection, req: &Call, lease: &Lease, operation: &str) -> Result<Authority> {
    let (revision,read_only,grant_id,key):(u64,bool,Option<String>,String)=db.prepare_cached(
        "SELECT p.permission_revision,p.read_only,p.grant_id,o.logical_key FROM zeek_effect_permits p
        JOIN zeek_operations o ON o.id=p.operation_id
        JOIN zeek_invocations i ON p.invocation_id=i.id
        JOIN zeek_attempts t ON t.id=p.attempt_id AND t.invocation_id=i.id
        WHERE o.id=?1 AND o.run_id=?2 AND o.generation=?3 AND o.status='running'
          AND o.claim_token=?4 AND i.run_id=o.run_id AND i.generation=o.generation AND i.status='running'
          AND t.status='running' AND t.kind='tool' AND t.run_id=o.run_id
          AND NOT EXISTS (SELECT 1 FROM zeek_processes stopped
              WHERE stopped.operation_id=o.id AND stopped.status IN ('stopping','recovery_required'))
          AND json_extract(o.snapshot_json,'$.permission_epoch')=p.permission_revision
          AND json_extract(o.snapshot_json,'$.normalized_action.request_digest')=p.native_digest
          AND (p.approval_id IS NULL OR EXISTS(SELECT 1 FROM zeek_approvals a
               WHERE a.id=p.approval_id AND a.operation_id=o.id AND a.run_id=o.run_id
               AND a.status='approved' AND a.request_version=o.version-1
               AND json_extract(a.snapshot_json,'$.action_digest')=json_extract(o.snapshot_json,'$.action_digest')))"
    )?.query_row(params![operation,lease.run_id,lease.generation,lease.token],
        |r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?)))
        .map_err(|_|changed())?;
    if let Some(id) = grant_id
        && !approvals::active(db, req, &id)?
    {
        return Err(changed());
    }
    let op = super::get(db, operation)?;
    if host::recorded(&op) || op["normalized_action"]["kind"] == "container_command" {
        super::files::require_host_owner(db, lease)?;
    }
    super::command_snapshot::validate_file(db, req, lease, &op)?;
    external::require_owner(db, lease, &op)?;
    super::mcp::require_parent(db, req, lease, &op)?;
    super::repository::current(db, lease, &op)?;
    super::isolation::current(db, req, lease, &op, &key)?;
    let action = &op["normalized_action"];
    let check = if external::recorded(&op) {
        external::scope
    } else if action["execution_scope"] == "command_snapshot" {
        super::command_snapshot::scope
    } else {
        crate::delegations::check_action
    };
    let scope = check(
        db,
        lease,
        op["invocation_id"].as_str().ok_or_else(changed)?,
        action["adapter"].as_str().ok_or_else(changed)?,
        &action["arguments"],
        &op["target"],
        &key,
    )?;
    if action["scope_digest"] != super::digest(&json!(scope))? {
        return Err(changed());
    }
    issue(db, req, lease, &op, revision, read_only)
}

pub fn admit(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    dispatch: Dispatch<'_>,
) -> Result<Admission> {
    admit_inner(db, req, lease, dispatch, None, None)
}

pub fn admit_reviewed(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    dispatch: Dispatch<'_>,
    review: &super::ReviewedCall,
) -> Result<Admission> {
    admit_inner(db, req, lease, dispatch, None, Some(review))
}

pub(crate) fn admit_mcp_round(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    dispatch: Dispatch<'_>,
    round: &super::mcp::Round,
) -> Result<Admission> {
    admit_inner(db, req, lease, dispatch, Some(round), None)
}

fn require_current_input(db: &Connection, req: &Call, lease: &Lease) -> Result<()> {
    let (_, steered) = execution::proposal_access(db, req, lease)?;
    if steered {
        return Err(conflict("A newer user input superseded this proposal."));
    }
    Ok(())
}

fn admit_inner(
    db: &Connection,
    req: &Call,
    lease: &Lease,
    dispatch: Dispatch<'_>,
    round: Option<&super::mcp::Round>,
    review: Option<&super::ReviewedCall>,
) -> Result<Admission> {
    let owner = Owner::Run(lease);
    require_current_input(db, req, lease)?;
    let p = dispatch.proposal;
    // A session label cannot turn a Windows workspace grant into a container
    // permit. Check the executor independently of the model's tool selection.
    let container = p.effect == Effect::ContainerCommand;
    if container
        && (p.tool != "run_shell"
            || lease.configuration["execution_mode"] != "isolated"
            || review.is_some()
            || round.is_some())
        || !container
            && matches!(
                p.tool.as_str(),
                "run_shell" | "run_validation" | "run_browser"
            )
            && lease.configuration["execution_mode"] != "trusted_local"
    {
        return Err(changed());
    }
    let external_kind = external::kind(&dispatch)?;
    let workspace = if external_kind.is_some() {
        if review.is_none() || round.is_some() {
            return Err(changed());
        }
        external::subject(db, lease, &p.tool)?
    } else if round.is_some() {
        super::mcp::subject(db, lease, &p.tool)?
    } else {
        subject(db, lease, &p.tool)?
    };
    super::web::validate(db, lease, &dispatch)?;
    super::repository::check(db, lease, &dispatch)?;
    if workspace != p.workspace_id
        || external_kind.is_none()
            && dispatch.context["working_copy_id"] != json!(lease.working_copy_id)
        || dispatch.context["mode"] != lease.configuration["execution_mode"]
        || dispatch.target["workspace_id"] != json!(lease.workspace_id)
        || !dispatch.arguments.is_object()
    {
        return Err(changed());
    }
    let actor = execution::get_invocation(db, dispatch.invocation)?;
    if actor["run_id"] != lease.run_id
        || actor["status"] != "running"
        || dispatch.context["candidate_task_id"]
            != json!(crate::delegations::candidate_task_id(
                db,
                dispatch.invocation
            )?)
    {
        return Err(changed());
    }
    let scoped = super::command_snapshot::selected(&dispatch, review)?;
    let check = if external_kind.is_some() {
        external::scope
    } else if scoped {
        super::command_snapshot::scope
    } else {
        crate::delegations::check_action
    };
    let scope = check(
        db,
        lease,
        dispatch.invocation,
        &p.tool,
        &dispatch.arguments,
        &dispatch.target,
        dispatch.key,
    )?;
    let host = host::validate(&dispatch, review, &scope)?;
    let read_only = dispatch.read_only || actor["kind"] == "command_check";
    let native = format!("sha256:{}", hex::encode(p.fingerprint));
    let tool = match p.tool.as_str() {
        "run_shell" | "run_validation" => "run_command",
        v => v,
    };
    let mut action = json!({"tool":tool,"adapter":p.tool,"request_digest":native,
        "arguments":dispatch.arguments,"high_risk":p.high_risk,"read_only_actor":read_only,
        "scope_digest":super::digest(&json!(scope))?});
    if container
        && let Some(blocked) =
            super::isolation::authorize(db, req, lease, &dispatch, &scope, &mut action)?
    {
        return Ok(blocked);
    }
    if host {
        host::describe(&mut action, &dispatch.target)?;
    }
    if scoped {
        super::command_snapshot::describe(&mut action, &dispatch.target);
    }
    if let Some(kind) = external_kind {
        action["kind"] = json!(kind);
    }
    if p.effect == Effect::FileRead
        && p.targets == zeekagent_security::Targets::AllInside
        && !p.high_risk
        && p.tool == "read_file"
    {
        action["workspace_observation"] = json!(true);
    }
    if round.is_some() {
        if !matches!(
            p.effect,
            Effect::Mcp {
                read_only: false,
                target_authorized: false
            }
        ) || !p.tool.starts_with("mcp_tool_")
            || !p.high_risk
            || read_only
            || dispatch.reusable
            || actor["kind"] != "main_agent"
            || !actor["parent_id"].is_null()
        {
            return Err(changed());
        }
        action["kind"] = json!("mcp_tool");
        action["tool_id"] = json!(p.tool);
    }
    if let Some(call) = review {
        call.bind(
            lease,
            dispatch.invocation,
            dispatch.key,
            &p.tool,
            &mut action,
        )?;
    }
    let mut plan = Plan {
        key: dispatch.key,
        invocation: Some(dispatch.invocation),
        action,
        target: dispatch.target,
        context: dispatch.context,
        permission_epoch: dispatch.permission_revision,
    };
    if let Some(round) = round {
        round.logical_target(&mut plan)?;
    }
    let revision = round
        .and_then(|r| r.revision.as_ref())
        .or_else(|| review.and_then(|v| v.revision.as_ref()));
    let op = super::ledger::proposal(db, req, owner, plan, revision)?;
    if op["status"] != "not_started" {
        return Err(Error::outstanding());
    }
    let auth = issue(db, req, lease, &op, dispatch.permission_revision, read_only)?;
    let mut approval = None;
    let mut grant_id = None;
    let decision = auth.decide(p);
    // A replacement always needs its own explicit review, even if the new
    // target would ordinarily be automatic. Hard denials remain final.
    if matches!(decision, Decision::Ask(_))
        || revision.is_some() && matches!(decision, Decision::Allow(_))
    {
        match approvals::request(
            db,
            req,
            owner,
            &op,
            p.high_risk,
            dispatch.reusable && revision.is_none(),
            review,
        )? {
            approvals::Authorization::Pending(id) => return Ok(Admission::Waiting(id)),
            approvals::Authorization::Denied => {
                return Ok(Admission::Denied("The action was not approved.".into()));
            }
            approvals::Authorization::Once(id) => approval = Some(id),
            approvals::Authorization::Grant(id) if revision.is_none() => grant_id = Some(id),
            approvals::Authorization::Grant(_) => return Err(changed()),
        }
    }
    let grant = match decision {
        Decision::Allow(g) => g,
        Decision::Deny(_) => {
            return Ok(Admission::Denied(
                "The current authority forbids this operation.".into(),
            ));
        }
        Decision::Ask(challenge) => challenge
            .approve_once(&auth.binding, p.fingerprint)
            .map_err(|_| changed())?,
    };
    let attempt_key;
    let (op, grant, key) = if let Some(round) = round {
        let ticket = approval.take().ok_or_else(changed)?;
        let (key, child) = round.register(db, req, lease, dispatch.key, &op, &ticket)?;
        if op["target"] != child["target"] {
            match approvals::authorization(db, req, lease, &child, true, false)? {
                approvals::Authorization::Once(id) => approval = Some(id),
                approvals::Authorization::Pending(id) => return Ok(Admission::Waiting(id)),
                _ => {
                    return Ok(Admission::Denied(
                        "The reconnected MCP request was not approved.".into(),
                    ));
                }
            }
        }
        let auth = issue(db, req, lease, &child, dispatch.permission_revision, false)?;
        let Decision::Ask(challenge) = auth.decide(p) else {
            return Err(changed());
        };
        let permit = challenge
            .approve_once(&auth.binding, p.fingerprint)
            .map_err(|_| changed())?;
        attempt_key = key;
        (child, permit, attempt_key.as_str())
    } else {
        (op, grant, dispatch.key)
    };
    let op_id = op["id"].as_str().ok_or_else(changed)?;
    let workspace_write = host
        || container
        || matches!(p.effect, Effect::WorkspaceCommand { read_only: false })
        || p.effect == Effect::GitProposal && op["target"]["phase"] != "read_remote_head";
    if scoped {
        super::command_snapshot::reserve(db, lease, &op)?;
    } else if workspace_write || matches!(p.effect, Effect::FileWrite | Effect::FileDelete) {
        let path = if workspace_write {
            "*"
        } else {
            op["target"]["path"].as_str().ok_or_else(changed)?
        };
        let available = if external_kind.is_some() {
            external::reserve(db, lease, &op)?
        } else {
            super::files::reserve(db, lease, path, op_id)?
        };
        if !available {
            return Ok(Admission::Denied(
                "A different development still owns the write target.".into(),
            ));
        }
    }
    let mut attempt_spec = AttemptSpec::tool(dispatch.invocation, key);
    if let Some((id, name)) = dispatch.public_call {
        attempt_spec = attempt_spec.bind_call(id, name, Some(op_id));
    }
    let registration = execution::begin_attempt(db, req, lease, &attempt_spec)?;
    if !registration.created {
        return Err(Error::outstanding());
    }
    let attempt = registration.snapshot["id"]
        .as_str()
        .ok_or_else(changed)?
        .to_owned();
    let operation = start(db, req, owner, &op)?;
    db.execute(
        "INSERT INTO zeek_effect_permits(operation_id,invocation_id,attempt_id,native_digest,
        permission_revision,read_only,grant_id,approval_id) VALUES(?,?,?,?,?,?,?,?)",
        params![
            op_id,
            dispatch.invocation,
            attempt,
            native,
            dispatch.permission_revision,
            read_only,
            grant_id,
            approval
        ],
    )?;
    Ok(Admission::Granted(Box::new(Admitted {
        grant,
        operation,
        attempt_id: attempt,
    })))
}
