//! One approval and effect receipt per HTTP hop. A redirect is evidence for
//! proposing a different target, never a permit for another connection.
use super::{self as effects, Admission, Dispatch, Owner};
use crate::{
    Call, Error, Result, Store, artifacts, configuration, delegations,
    execution::{self, Lease},
    providers, settings,
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::{sync::Arc, time::Duration};
use zeekagent_models::client::Cancellation;
use zeekagent_network::{self as net, Limits, Prepared, Search};
use zeekagent_security::{Authority, AuthorizedAction, Effect};

fn forbidden() -> Error {
    Error::new(
        403,
        "permission_denied",
        "The web request target, credential or permission changed.",
    )
}
fn unsafe_response() -> Error {
    Error::new(
        422,
        "invalid_request",
        "The network request or response is invalid.",
    )
}
fn request(lease: &Lease) -> Call {
    let mut req = Call::new("webTool");
    req.epoch = lease.epoch.clone();
    req
}

fn search(db: &Connection, workspace: Option<&str>, active: &Value) -> Result<Option<Search>> {
    if active["enabled"] != true {
        return Ok(None);
    }
    let Some(id) = active["credential_ref"].as_str() else {
        return Ok(None);
    };
    let actual = match providers::search_identity(db, id, workspace) {
        Ok(binding) => binding,
        Err(e) if matches!(e.status, 403 | 404) || e.code == "credential_unavailable" => {
            return Ok(None);
        }
        Err(e) => return Err(e),
    };
    let global = settings::read(db)?;
    let user = &global["search"];
    // An overlay cannot move an existing personal credential to another provider.
    if actual.1.is_none() && user["credential_ref"] == id && user["provider"] != active["provider"]
    {
        return Ok(None);
    }
    let configured = actual.1.is_none()
        && user["enabled"] == true
        && user["credential_ref"] == id
        && user["provider"] == active["provider"];
    Ok(Some(Search {
        provider: serde_json::from_value(active["provider"].clone()).map_err(|_| forbidden())?,
        credential_id: id.into(),
        revision: actual.0,
        configured,
    }))
}

pub(crate) fn freeze(db: &Connection, workspace: Option<&str>, active: &Value) -> Result<Value> {
    Ok(json!(search(db, workspace, active)?))
}

fn effective_search(db: &Connection, lease: &Lease) -> Result<Value> {
    let mut effective = settings::read(db)?["search"].clone();
    if let Some(workspace) = &lease.workspace_id
        && let Some(raw) = db
            .prepare_cached("SELECT body FROM zeek_workspace_settings WHERE workspace_id=?")?
            .query_row([workspace], |r| r.get::<_, String>(0))
            .optional()?
    {
        let patch: Value = serde_json::from_str(&raw)?;
        if let Some(layer) = patch.get("search") {
            settings::merge(&mut effective, layer)
        }
    }
    Ok(effective)
}

fn selected(db: &Connection, lease: &Lease) -> Result<Option<Search>> {
    let effective = effective_search(db, lease)?;
    if effective != lease.configuration["search"] {
        return Ok(None);
    }
    let current = search(db, lease.workspace_id.as_deref(), &effective)?;
    if json!(current) != lease.configuration["search_binding"] {
        return Ok(None);
    }
    Ok(current)
}

/// Preserve the local configuration diagnostic for an enabled but unbound
/// search. No provider, credential or network action is selected here.
fn missing_key(db: &Connection, lease: &Lease) -> Result<bool> {
    let frozen = &lease.configuration["search"];
    Ok(lease.configuration["search_binding"].is_null()
        && frozen["enabled"] == true
        && frozen["credential_ref"].is_null()
        && effective_search(db, lease)? == *frozen)
}

pub fn search_enabled(db: &Connection, lease: &Lease) -> Result<bool> {
    Ok(missing_key(db, lease)?
        || lease.configuration["search_binding"].is_object() && selected(db, lease)?.is_some())
}

const ARTIFACT_LIMIT: usize = 16 * 1024 * 1024;

pub(crate) fn configured(raw: Option<&Value>) -> Result<Limits> {
    let Some(raw) = raw else {
        return Ok(Limits::default());
    };
    let invalid = || {
        Error::new(
            422,
            "invalid_request",
            "Use positive web response and preview limits and 0 to 10 redirects.",
        )
    };
    let limits: Limits = serde_json::from_value(raw.clone()).map_err(|_| invalid())?;
    if limits.max_response_bytes == 0 || limits.preview_chars == 0 || limits.max_redirects > 10 {
        return Err(invalid());
    }
    Ok(limits)
}

pub fn limits(lease: &Lease) -> Result<Limits> {
    configured(lease.configuration.get("web")).map_err(|_| forbidden())
}

fn prepared(db: &Connection, lease: &Lease, tool: &str, arguments: &Value) -> Result<Prepared> {
    if !configuration::allowed_tools(db, &lease.configuration)?.contains(tool) {
        return Err(forbidden());
    }
    let binding = if tool == "web_search" {
        if missing_key(db, lease)? {
            return Err(Error::new(
                422,
                "credential_unavailable",
                "Configure settings.search.credential_ref with a search_api_key credential for the next turn.",
            ));
        }
        Some(selected(db, lease)?.ok_or_else(forbidden)?)
    } else {
        None
    };
    let configured = limits(lease)?;
    if configured.max_response_bytes > ARTIFACT_LIMIT {
        return Err(Error::new(
            422,
            "invalid_request",
            "The web response budget exceeds the 16 MiB artifact limit. Lower settings.web.max_response_bytes and start a new turn.",
        ));
    }
    let workspace = super::admission::subject(db, lease, tool)?;
    Prepared::new(&workspace, tool, arguments, configured, binding).map_err(|_| unsafe_response())
}

fn target(lease: &Lease, plan: &Prepared) -> Value {
    let mut value = plan.target();
    value["workspace_id"] = json!(lease.workspace_id);
    value
}

pub(super) fn validate(db: &Connection, lease: &Lease, dispatch: &Dispatch<'_>) -> Result<()> {
    let action = dispatch.proposal;
    if !matches!(action.tool.as_str(), "web_search" | "web_fetch") {
        if matches!(action.effect, Effect::Network { .. }) {
            return Err(forbidden());
        }
        return Ok(());
    }
    let policy = prepared(db, lease, &action.tool, &dispatch.arguments)?;
    if policy.action() != action
        || dispatch.target != target(lease, &policy)
        || dispatch.arguments != *policy.arguments()
        || dispatch.reusable && action.high_risk
    {
        return Err(forbidden());
    }
    Ok(())
}

pub enum Hop {
    Waiting,
    Refused(String),
    Redirect(String),
    Dispatch(Box<Approved>),
}
pub struct Approved {
    operation: String,
    attempt: String,
    permit: AuthorizedAction,
    plan: Prepared,
}

pub struct Proposal<'a> {
    pub actor: &'a str,
    pub public_call: Option<(&'a str, &'a str)>,
    pub key: &'a str,
    pub tool: &'a str,
    pub args: &'a Value,
    pub read_only: bool,
}

/// A prior successful redirect may be read back while waiting for a later
/// hop's approval. No paid search or completed/unknown action is resent.
pub fn admit(db: &Connection, req: &Call, lease: &Lease, input: Proposal<'_>) -> Result<Hop> {
    execution::validate_lease(db, req, lease)?;
    let plan = prepared(db, lease, input.tool, input.args)?;
    let owner = Owner::Run(lease);
    let candidate = delegations::candidate_task_id(db, input.actor)?;
    let policy = delegations::guard_keyed(db, lease, input.actor, input.tool, input.key)?;
    if execution::get_invocation(db, input.actor)?["kind"] == "subagent"
        && (plan.search().is_none_or(|s| !s.configured)
            || !policy.unrestricted_reads()
            || lease.configuration["historical_boundary"].is_object())
    {
        return Ok(Hop::Refused(
            "The assignment cannot use an unapproved web target or export restricted input.".into(),
        ));
    }
    let context = json!({"mode":lease.configuration["execution_mode"],"working_copy_id":lease.working_copy_id,
        "candidate_task_id":candidate});
    let revision = execution::permission_revision(db, &lease.session_id)?;
    if let Some(op) = effects::registered(db, owner, input.key)?
        && op["status"] != "not_started"
    {
        let action = &op["normalized_action"];
        if input.tool != "web_fetch"
            || op["status"] != "succeeded"
            || op["invocation_id"] != input.actor
            || op["generation"] != lease.generation
            || op["permission_epoch"] != revision
            || op["target"] != target(lease, &plan)
            || op["execution_context"] != context
            || action["adapter"] != input.tool
            || action["arguments"] != *plan.arguments()
            || action["scope_digest"] != effects::digest(&json!(policy))?
            || action["request_digest"]
                != format!("sha256:{}", hex::encode(plan.action().fingerprint))
            || op["result"]["url"] != plan.url()
            || !matches!(op["result"]["status_code"].as_u64(), Some(300..=399))
        {
            return Err(forbidden());
        }
        let granted = db
            .prepare_cached(
                "SELECT p.grant_id,a.status FROM zeek_effect_permits p
            LEFT JOIN zeek_approvals a ON p.approval_id=a.id AND a.operation_id=p.operation_id
            WHERE p.operation_id=? AND p.invocation_id=? AND p.permission_revision=?",
            )?
            .query_row(params![op["id"].as_str(), input.actor, revision], |r| {
                Ok((
                    r.get::<_, Option<String>>(0)?,
                    r.get::<_, Option<String>>(1)?,
                ))
            })
            .optional()?
            .ok_or_else(forbidden)?;
        if granted.1.as_deref() != Some("approved")
            && !effects::active_grant(db, req, granted.0.as_deref().ok_or_else(forbidden)?)?
        {
            return Err(forbidden());
        }
        return Ok(Hop::Redirect(
            op["result"]["location"]
                .as_str()
                .ok_or_else(forbidden)?
                .into(),
        ));
    }
    if input.read_only && plan.search().is_none_or(|s| !s.configured) {
        return Err(forbidden());
    }
    let admission = effects::admit(
        db,
        req,
        lease,
        Dispatch {
            key: input.key,
            public_call: input.public_call,
            invocation: input.actor,
            proposal: plan.action(),
            arguments: plan.arguments().clone(),
            target: target(lease, &plan),
            context,
            permission_revision: revision,
            read_only: input.read_only,
            reusable: input.tool == "web_fetch" && !plan.action().high_risk,
        },
    )?;
    Ok(match admission {
        Admission::Waiting(id) => {
            execution::apply(
                db,
                req,
                lease,
                execution::Action::WaitApproval {
                    approval_ids: vec![id],
                },
            )?;
            Hop::Waiting
        }
        Admission::Denied(reason) => Hop::Refused(reason),
        Admission::Granted(authorized) => {
            let operation = authorized.operation["id"]
                .as_str()
                .ok_or_else(forbidden)?
                .into();
            Hop::Dispatch(Box::new(Approved {
                operation,
                attempt: authorized.attempt_id,
                permit: authorized.grant,
                plan,
            }))
        }
    })
}

fn authority(
    db: &Connection,
    req: &Call,
    owner: &Lease,
    id: &str,
    plan: &Prepared,
) -> Result<Authority> {
    let current = prepared(db, owner, &plan.action().tool, plan.arguments())?;
    if current.action() != plan.action() {
        return Err(forbidden());
    }
    effects::authority(db, req, owner, id)
}

async fn live(
    store: &Store,
    owner: &Arc<Lease>,
    operation: &str,
    plan: &Prepared,
) -> Result<Authority> {
    configuration::refresh_resources(store, owner.workspace_id.as_deref(), None).await?;
    let lease = owner.clone();
    let id = operation.to_owned();
    let expected = plan.clone();
    store
        .read(move |db| authority(db, &request(&lease), &lease, &id, &expected))
        .await
}

enum End {
    Error(&'static str),
    Unknown,
    Received {
        value: Value,
        file: Option<Box<artifacts::PreparedOutput>>,
    },
}

pub struct Receipt {
    pub operation: String,
    pub attempt: String,
    plan: Prepared,
    result: End,
}

async fn receive(
    store: &Arc<Store>,
    owner: &Arc<Lease>,
    operation: &str,
    plan: &Prepared,
    permit: AuthorizedAction,
    cancel: &Cancellation,
) -> Result<End> {
    let deadline = owner.configuration["limits"]["tool_timeout_seconds"]
        .as_u64()
        .filter(|v| *v > 0)
        .ok_or_else(forbidden)?
        .min(30);
    let connect = async {
        let key = match plan.search() {
            Some(binding) => {
                Some(providers::search_token(store, binding, owner.workspace_id.as_deref()).await?)
            }
            None => None,
        };
        let current = live(store, owner, operation, plan).await?;
        let channel = plan
            .clone()
            .resolve(permit, &current, key)
            .await
            .map_err(|_| forbidden())?;
        let fresh = live(store, owner, operation, plan).await?;
        Ok::<_, Error>((channel, fresh))
    };
    let timer = tokio::time::sleep(Duration::from_secs(deadline));
    tokio::pin!(timer);
    let (channel, fresh) = tokio::select! {
        biased;
        _=cancel.wait()=>return Err(forbidden()),
        _=&mut timer=>return Err(forbidden()),
        ready=connect=>ready?
    };
    let uncertain = || {
        if plan.search().is_some() {
            End::Unknown
        } else {
            End::Error("The web request was interrupted.")
        }
    };
    let response = tokio::select! {
        biased;
        _=cancel.wait()=>return Ok(uncertain()),
        _=&mut timer=>return Ok(uncertain()),
        r=channel.send(&fresh)=>match r{
            Ok(r)=>r,
            Err(net::Error::Unconfirmed)=>return Ok(uncertain()),
            Err(net::Error::Limit)=>return Ok(End::Error("The web response exceeded its size limit.")),
            Err(_)=>return Ok(End::Error("The web request failed or returned an unsupported response."))
        }
    };
    live(store, owner, operation, plan).await?;
    let mut value = response.value;
    let file = if let Some(file) = response.file {
        let active = owner.clone();
        let op = operation.to_owned();
        let publication = store.clone();
        let output = tokio::task::spawn_blocking(move || {
            artifacts::prepare_output(
                &publication,
                Owner::Run(&active),
                &op,
                file.name,
                &file.media,
                &file.bytes,
                ARTIFACT_LIMIT as u64,
            )
        })
        .await
        .map_err(|_| unsafe_response())??;
        value["artifact_id"] = json!(output.id());
        value["digest"] = json!(output.digest());
        Some(output)
    } else {
        None
    };
    Ok(End::Received {
        value,
        file: file.map(Box::new),
    })
}

impl Approved {
    pub async fn send(
        self,
        store: &Arc<Store>,
        owner: &Arc<Lease>,
        cancel: &Cancellation,
    ) -> Receipt {
        let Self {
            operation,
            attempt,
            permit,
            plan,
        } = self;
        let result = receive(store, owner, &operation, &plan, permit, cancel)
            .await
            .unwrap_or(End::Error(
                "The current network authority or credential was unavailable.",
            ));
        Receipt {
            operation,
            attempt,
            plan,
            result,
        }
    }
}

impl Receipt {
    pub fn redirect(&self) -> Option<&str> {
        match &self.result {
            End::Received { value, file: None } => value["location"].as_str(),
            _ => None,
        }
    }

    pub fn publish(
        self,
        db: &Connection,
        req: &Call,
        owner: &Lease,
    ) -> Result<(effects::Outcome, Value)> {
        use effects::Outcome;
        let id = &self.operation;
        let available = authority(db, req, owner, id, &self.plan).is_ok();
        Ok(match self.result {
            End::Unknown => (
                Outcome::Unknown,
                json!({"reconcile":true,"usage":{"source":"unavailable"}}),
            ),
            End::Error(reason) => (Outcome::Failed, json!({"error":reason})),
            End::Received { .. } if !available => (
                Outcome::Failed,
                json!({"error":"The web result was withheld."}),
            ),
            End::Received { value, file } => {
                if let Some(output) = file {
                    artifacts::attach(
                        db,
                        req,
                        Owner::Run(owner),
                        &output,
                        json!({"kind":"tool","tool":self.plan.action().tool,"url":self.plan.url()}),
                    )?;
                }
                (Outcome::Succeeded, value)
            }
        })
    }
}
