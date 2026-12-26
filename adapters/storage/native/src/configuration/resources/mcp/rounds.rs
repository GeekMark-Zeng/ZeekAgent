//! The approved MCP action is a local envelope. A physical request is
//! re-authorized for each round, including each explicit user answer.
use super::*;
use crate::{effects, execution};

pub(crate) fn check_answer(
    db: &Connection,
    run: &str,
    generation: i64,
    session: &str,
    schema: &Value,
) -> Result<()> {
    let op = effects::get(db, field(schema, "x-zeek-mcp-round")?)?;
    let action = &op["normalized_action"];
    let target = &op["target"];
    let parent = effects::get(db, field(action, "parent_operation_id")?)?;
    if op["run_id"] != run
        || op["generation"] != generation
        || op["status"] != "succeeded"
        || op["result"]["input_required"] != true
        || action["kind"] != "mcp_round"
        || target["session_id"] != session
        || parent["status"] != "not_started"
        || parent["action_digest"] != action["parent_digest"]
        || parent["run_id"] != run
        || parent["generation"] != generation
        || op["permission_epoch"] != execution::permission_revision(db, session)?
    {
        return Err(forbidden());
    }
    effects::mcp::check_lineage(&parent, &op)?;
    effects::mcp::require_permit(db, &parent, &op)?;
    let live:Option<(i64,String,String)>=db.prepare_cached("SELECT c.version,c.job_id,j.payload_json FROM zeek_mcp_connections c
        JOIN zeek_jobs j ON j.id=c.job_id AND j.status='succeeded'
        JOIN zeek_mcp_tools t ON c.server_id=t.server_id AND c.server_version=t.server_version
        JOIN zeek_approvals a ON a.id=? AND a.status='approved' AND a.operation_id=?
        WHERE c.session_id=? AND c.id=? AND c.status='ready' AND json_extract(c.snapshot_json,'$.protocol_version')=?
        AND t.id=? AND t.version=? AND t.deleted=0 AND json_extract(t.snapshot_json,'$.enabled')=1
        AND json_extract(t.snapshot_json,'$.catalog_approved')=1 AND c.catalog_digest=? AND c.server_version=?
        AND EXISTS (SELECT 1 FROM zeek_operations z JOIN zeek_approvals g ON g.operation_id=z.id
            WHERE z.job_id=c.job_id AND z.status='succeeded' AND z.logical_key='connect'
                AND g.job_id=c.job_id AND g.status='approved'
                AND json_extract(g.snapshot_json,'$.action_digest')=json_extract(z.snapshot_json,'$.action_digest'))"
        )?.query_row(params![
            action["approval_id"].as_str(),parent["id"].as_str(),session,target["connection_id"].as_str(),
            target["protocol_version"].as_str(),
            target["tool_id"].as_str(),
            target["tool_version"].as_i64(),target["catalog_digest"].as_str(),target["server_version"].as_i64()
        ],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?;
    let (version, job, payload) = live.ok_or_else(forbidden)?;
    let binding: Value = serde_json::from_str(&payload)?;
    let mut current = target.clone();
    current["connection_version"] = json!(version);
    current["connection_job_id"] = json!(job);
    let server = active(
        db,
        target["workspace_id"].as_str(),
        field(target, "server_id")?,
    )?;
    if !effects::mcp::compatible(target, &current)
        || binding["server"] != server
        || binding["execution_context"] != op["execution_context"]
        || binding["permission_revision"] != op["permission_epoch"]
        || [
            "credential_id",
            "credential_revision",
            "session_id",
            "workspace_id",
            "connection_id",
        ]
        .iter()
        .any(|k| binding[*k] != target[*k])
        || binding["credential_id"] != json!(oauth::credential_id(db, &server)?)
        || binding["credential_revision"]
            != json!(runtime::credential(db, &server)?.map(|v| v.revision()))
    {
        return Err(forbidden());
    }
    Ok(())
}

mod receipt;
use crate::{
    effects::{
        Admission, Dispatch, Owner,
        mcp::{History, Round},
    },
    execution::{Action, Outcome},
};
use receipt::Evidence;
use std::sync::Arc;
use zeekagent_kernel::Lease;
use zeekagent_mcp::elicitation::{self, Prompt};
use zeekagent_models::client::Cancellation;

pub struct Task {
    pub lease: Arc<Lease>,
    pub actor: String,
    pub key: String,
    pub call_id: String,
    pub request: zeekagent_tools::Request,
}

pub enum Progress {
    Pending,
    Denied(String),
    Startup(Startup),
    Received(Box<Receipt>),
}

pub struct Startup(Arc<Task>, Value);

impl Startup {
    /// The caller commits this job and the local error observation together.
    /// An interrupted tool step must never turn into an implicit call on retry.
    pub fn enqueue(self, db: &Connection, req: &Call) -> Result<String> {
        let task = self.0;
        let lease = &task.lease;
        require_actor(db, req, &task)?;
        if pending_inputs(db, lease)?
            || effects::registered(db, Owner::Run(lease), &task.key)?.is_some()
        {
            return Ok("The MCP request requires a new review.".into());
        }
        if lease.workspace_id.is_some() {
            crate::delegations::guard_keyed(db, lease, &task.actor, &task.request.name, &task.key)?;
        }
        let mut matches = discovery::disconnected(db, lease, Some(&task.request.name))?;
        let Some(binding) = matches.pop() else {
            return Ok("The frozen MCP tool or server changed. Start a new turn.".into());
        };
        if !matches.is_empty() {
            return Err(conflict());
        }
        let context = json!({"mode":lease.configuration["execution_mode"]});
        let row = connections::request(
            db,
            req,
            &binding.server,
            &lease.session_id,
            &context,
            &self.1,
        )?;
        let job = field(&row, "job_id")?;
        Ok(format!(
            "MCP is not connected for this session. Review startup job {job} at /api/v1/jobs/{job}. \
             Retry the tool only after the job succeeds."
        ))
    }
}

enum Body {
    Uncertain,
    Failed(String),
    Received {
        payload: Value,
        prompt: Option<Prompt>,
        evidence: Box<Evidence>,
    },
}

pub struct Receipt {
    call_id: String,
    child: Value,
    parent: Value,
    tool: McpInvocation,
    key: String,
    attempt: Option<String>,
    body: Body,
}

pub struct ResultMessage {
    pub attempt: String,
    pub failed: bool,
    pub value: Value,
}

fn prompt(op: &Value, data: &Value) -> Result<Option<Prompt>> {
    let Some(mut content) = elicitation::parse(data).map_err(failure)? else {
        return Ok(None);
    };
    content.input_schema["x-zeek-mcp-round"] = op["id"].clone();
    Ok(Some(content))
}

fn answer(db: &Connection, lease: &Lease, op: &Value, form: &Value) -> Result<Option<Value>> {
    let query:Option<(String,String,String,String,Option<String>)>=db.prepare_cached(
        "SELECT q.status,q.input_schema,q.id,q.snapshot_json,i.snapshot_json FROM zeek_run_questions q
         LEFT JOIN zeek_run_inputs i ON i.id=q.input_id AND q.run_id=i.run_id AND i.status='applied'
         WHERE q.run_id=? AND q.generation=? AND q.reason='mcp_elicitation'
         AND json_extract(q.input_schema,'$.x-zeek-mcp-round')=?"
    )?.query_row(params![lease.run_id,lease.generation,op["id"].as_str()],|r|
        Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?))).optional()?;
    let Some((status, schema, question_id, snapshot, input)) = query else {
        return if op["result"]["reconciled"] == true {
            Ok(None)
        } else {
            Err(conflict())
        };
    };
    let question: Value = serde_json::from_str(&snapshot)?;
    let item: Value = serde_json::from_str(&input.ok_or_else(conflict)?)?;
    if status != "answered"
        || question["status"] != "answered"
        || question["id"] != question_id
        || question["run_id"] != lease.run_id
        || question["generation"] != lease.generation
        || serde_json::from_str::<Value>(&schema)? != *form
        || question["input_schema"] != *form
        || item["run_id"] != lease.run_id
        || item["kind"] != "answer"
        || item["status"] != "applied"
        || item["id"] != question["input_id"]
        || item["question_id"] != question_id
        || item["expected_generation"] != lease.generation
        || item["applied_generation"] != lease.generation
    {
        return Err(conflict());
    }
    check_answer(db, &lease.run_id, lease.generation, &lease.session_id, form)?;
    Ok(Some(item["input"].clone()))
}

fn require_actor(db: &Connection, req: &Call, task: &Task) -> Result<()> {
    execution::validate_lease(db, req, &task.lease)?;
    let actor = execution::get_invocation(db, &task.actor)?;
    if actor["kind"] != "main_agent"
        || actor["parent_id"].is_string()
        || actor["run_id"] != task.lease.run_id
        || actor["generation"] != task.lease.generation
        || actor["status"] != "running"
    {
        return Err(forbidden());
    }
    Ok(())
}

fn scoped(db: &Connection, req: &Call, task: &Task) -> Result<McpInvocation> {
    require_actor(db, req, task)?;
    tools::prepare_mcp(db, &task.lease, &task.request.name, &task.request.arguments)
}

fn pending_inputs(db: &Connection, lease: &Lease) -> Result<bool> {
    Ok(db
        .prepare_cached("SELECT 1 FROM zeek_run_inputs WHERE run_id=? AND status='pending'")?
        .exists([&lease.run_id])?)
}

pub async fn execute(
    store: &Arc<Store>,
    req: Call,
    task: Task,
    stop: &Cancellation,
) -> Result<Progress> {
    let req = Arc::new(req);
    let request = req.clone();
    let (task, revision, prepared, startup) = store
        .read(move |db| {
            let mut t = task;
            require_actor(db, &request, &t)?;
            let revision = effects::edits::replacement(
                db,
                &t.lease.run_id,
                t.lease.generation,
                &t.actor,
                &t.key,
                Some((&t.request.name, &t.request.arguments)),
            )?;
            if let Some(edit) = &revision {
                t.key = edit.key.clone();
                t.request.arguments = edit.arguments.clone();
            }
            let history = History::load(db, &t.lease, &t.key, &t.actor)?;
            let name = &t.request.name;
            let args = &t.request.arguments;
            let mut startup = None;
            let prepared = match tools::ready_mcp(db, &t.lease, name, args)? {
                Some(tool) => Some((tool, history)),
                None if history.parent.is_none() && revision.is_none() => {
                    let mut bindings = discovery::disconnected(db, &t.lease, Some(name))?;
                    let binding = bindings.pop().ok_or_else(forbidden)?;
                    startup = Some(field(&binding.server, "id")?.to_owned());
                    if !zeekagent_mcp::accepts_arguments(&binding.tool["input_schema"], args)
                        .map_err(failure)?
                    {
                        return Err(invalid(
                            "The MCP arguments do not satisfy the frozen schema.",
                        ));
                    }
                    None
                }
                None => return Err(forbidden()),
            };
            Ok((Arc::new(t), revision, prepared, startup))
        })
        .await?;
    let Some((tool, history)) = prepared else {
        refresh(store, task.lease.workspace_id.as_deref(), None, "mcp").await?;
        if stop.cancelled() {
            return Err(forbidden());
        }
        let selected = container::selection(
            store,
            &task.lease.configuration["execution_mode"],
            &task.lease.session_id,
            startup.as_deref().ok_or_else(forbidden)?,
        )
        .await?;
        return Ok(Progress::Startup(Startup(task, selected)));
    };
    let mut state = None;
    let mut response = None;
    if let Some(previous) = &history.previous {
        let data = receipt::load(store, previous).await?;
        let prompt = prompt(previous, &data)?;
        if previous["result"]["input_required"] != prompt.is_some() {
            return Err(conflict());
        }
        if let Some(ref form) = prompt {
            let schema = form.input_schema.clone();
            let owner = task.lease.clone();
            let op = previous.clone();
            response = store
                .read(move |db| answer(db, &owner, &op, &schema))
                .await?;
        }
        if let Some(input) = &response {
            state = Some(
                prompt
                    .ok_or_else(conflict)?
                    .answer(input)
                    .map_err(failure)?,
            );
        } else {
            if previous["result"]["reconciled"] != true {
                return Err(conflict());
            }
            let parent = history.parent.ok_or_else(conflict)?;
            let evidence =
                Evidence::stage(store, &task, previous, &data, prompt.is_some(), true).await?;
            return Ok(Progress::Received(Box::new(Receipt {
                call_id: task.call_id.clone(),
                child: previous.clone(),
                parent,
                tool,
                key: task.key.clone(),
                attempt: None,
                body: Body::Received {
                    payload: data,
                    prompt,
                    evidence: Box::new(evidence),
                },
            })));
        }
    }
    let round = Round {
        revision,
        history,
        response,
        transport: tool.target.clone(),
    };
    let t = task.clone();
    let request = req.clone();
    let original = tool.clone();
    let delegated = store
        .write(move |db| {
            if scoped(db, &request, &t)? != original || pending_inputs(db, &t.lease)? {
                return Err(conflict());
            }
            let out = effects::admit_mcp_round(
                db,
                &request,
                &t.lease,
                Dispatch {
                    key: &t.key,
                    public_call: Some((&t.call_id, &original.proposal.tool)),
                    invocation: &t.actor,
                    proposal: &original.proposal,
                    arguments: original.arguments,
                    target: original.target,
                    context: original.context,
                    permission_revision: original.permission_revision,
                    read_only: false,
                    reusable: false,
                },
                &round,
            )?;
            if let Admission::Waiting(id) = &out {
                execution::apply(
                    db,
                    &request,
                    &t.lease,
                    Action::WaitApproval {
                        approval_ids: vec![id.clone()],
                    },
                )?;
            }
            let parent =
                effects::registered(db, Owner::Run(&t.lease), &t.key)?.ok_or_else(conflict)?;
            Ok((out, parent))
        })
        .await;
    let (decision, parent) = match delegated {
        Ok(v) => v,
        Err(e) if e.status == 403 || e.status == 409 => {
            return Ok(Progress::Denied(
                "The MCP operation requires a new review.".into(),
            ));
        }
        Err(e) => return Err(e),
    };
    let permit = match decision {
        Admission::Granted(p) => *p,
        Admission::Denied(reason) => return Ok(Progress::Denied(reason)),
        Admission::Waiting(_) => return Ok(Progress::Pending),
    };
    let child = permit.operation;
    let sent = tools::invoke(
        store,
        &req,
        &task.lease,
        tool.clone(),
        permit.grant,
        stop,
        tools::Interaction::Round(state),
    )
    .await;
    let body = match sent {
        Ok(data) => {
            let prompt = prompt(&child, &data)?;
            let evidence =
                Evidence::stage(store, &task, &child, &data, prompt.is_some(), false).await;
            match evidence {
                Ok(evidence) => Body::Received {
                    payload: data,
                    prompt,
                    evidence: Box::new(evidence),
                },
                Err(_) => Body::Uncertain,
            }
        }
        Err(e) if e.code == "operation_result_unknown" => Body::Uncertain,
        Err(e) => Body::Failed(e.message),
    };
    Ok(Progress::Received(Box::new(Receipt {
        call_id: task.call_id.clone(),
        child,
        parent,
        tool,
        key: task.key.clone(),
        attempt: Some(permit.attempt_id),
        body,
    })))
}

impl Receipt {
    /// A prompt and the positive receipt for the originating POST have one
    /// transaction. The parent remains unstarted until a terminal tool result.
    pub fn settle(
        self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        checkpoint: Value,
    ) -> Result<Option<ResultMessage>> {
        let owner = Owner::Run(lease);
        let child = field(&self.child, "id")?;
        let parent = field(&self.parent, "id")?;
        let action = &self.child["normalized_action"];
        let actor = field(&self.parent, "invocation_id")?;
        let name = &self.tool.proposal.tool;
        if effects::get(db, child)? != self.child
            || effects::get(db, parent)? != self.parent
            || action["parent_operation_id"] != parent
            || !effects::mcp::compatible(&self.child["target"], &self.tool.target)
            || self.attempt.is_some() && self.child["target"] != self.tool.target
            || self.parent["execution_context"] != self.tool.context
            || self.parent["normalized_action"]["arguments"] != self.tool.arguments
            || self.parent["generation"] != lease.generation
            || self.parent["run_id"] != lease.run_id
        {
            return Err(conflict());
        }
        let authorized =
            effects::mcp::approved(db, req, lease, &self.parent, field(action, "approval_id")?)
                .is_ok()
                && tools::prepare_mcp(db, lease, name, &self.tool.arguments)
                    .is_ok_and(|actual| actual == self.tool)
                && self
                    .attempt
                    .as_ref()
                    .is_none_or(|_| effects::authority(db, req, lease, child).is_ok());
        let data = if authorized {
            self.body
        } else {
            Body::Uncertain
        };
        let (status, result) = match &data {
            Body::Received {
                prompt, evidence, ..
            } if self.attempt.is_some() => (
                effects::Outcome::Succeeded,
                evidence.child(db, req, owner, name, prompt.is_some())?,
            ),
            Body::Uncertain => (effects::Outcome::Unknown, json!({"reconcile":true})),
            Body::Failed(why) => (effects::Outcome::Failed, json!({"error":why})),
            Body::Received { .. } => (effects::Outcome::Succeeded, self.child["result"].clone()),
        };
        if let Some(attempt) = &self.attempt {
            effects::settle(db, req, owner, child, status, result)?;
            let failed = !matches!(status, effects::Outcome::Succeeded);
            execution::finish_attempt(db,req,lease,attempt,if failed{"failed"}else{"succeeded"},None,
                failed.then(||json!({"code":if matches!(status,effects::Outcome::Unknown){"operation_result_unknown"}else{"tool_failed"},
                    "message":"The MCP round did not produce a deliverable receipt."})))?;
        }
        match data {
            Body::Uncertain => {
                if self.attempt.is_none() {
                    return Err(conflict());
                }
                // The dispatched request still needs a receipt on cancellation.
                // Preserve its unknown effect, but never checkpoint a revoked
                // cursor as resumable or allow a replacement send.
                if execution::validate_lease(db, req, lease).is_err() {
                    execution::recover_worker(db, req, lease)?;
                    return Ok(None);
                }
                execution::save_checkpoint(db, req, lease, checkpoint)?;
                execution::apply(
                    db,
                    req,
                    lease,
                    Action::Finish {
                        outcome: Outcome::RecoveryRequired,
                        reason: Some("Reconcile the MCP round before continuing.".into()),
                    },
                )?;
                Ok(None)
            }
            Body::Received {
                prompt: Some(form), ..
            } => {
                execution::save_checkpoint(db, req, lease, checkpoint)?;
                execution::apply(
                    db,
                    req,
                    lease,
                    Action::Ask {
                        prompt: form.text,
                        input_schema: form.input_schema,
                        reason: "mcp_elicitation".into(),
                    },
                )?;
                Ok(None)
            }
            terminal => {
                let target = execution::begin_attempt(
                    db,
                    req,
                    lease,
                    &execution::AttemptSpec::tool(actor, &self.key).bind_call(
                        &self.call_id,
                        name,
                        Some(parent),
                    ),
                )?;
                if !target.created {
                    return Err(conflict());
                }
                effects::start(db, req, owner, &self.parent)?;
                let (status, receipt, mut observation) = match terminal {
                    Body::Received {
                        prompt: None,
                        payload,
                        evidence,
                    } => {
                        let receipt = evidence.parent(db, req, owner, name)?;
                        (
                            effects::Outcome::Succeeded,
                            receipt,
                            json!({"operation_id":parent,"result":payload}),
                        )
                    }
                    Body::Failed(why) => (
                        effects::Outcome::Failed,
                        json!({"error":why}),
                        json!({"operation_id":parent,"error":why}),
                    ),
                    _ => return Err(conflict()),
                };
                effects::settle(db, req, owner, parent, status, receipt)?;
                effects::edits::annotate(&self.parent, &mut observation);
                Ok(Some(ResultMessage {
                    attempt: field(&target.snapshot, "id")?.to_owned(),
                    failed: !matches!(status, effects::Outcome::Succeeded),
                    value: observation,
                }))
            }
        }
    }
}
