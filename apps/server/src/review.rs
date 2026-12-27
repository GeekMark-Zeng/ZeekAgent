//! Orchestrate an isolated verification invocation. The host owns provider
//! accounting, cancellation and the restricted file/command/browser adapters.
use crate::workers::call;
use serde_json::{Value, json};
use std::{collections::BTreeSet, future::Future, sync::Arc};
use verification::{Materialized, ReviewRequest};
use zeekagent_model_api::{Completion, Content, Message, Parameter, ToolDefinition};
use zeekagent_model_api::{ModelRequest, ModelResponse, ToolCall};
use zeekagent_models::client::Cancellation;
use zeekagent_runtime::Cursor;
use zeekagent_storage::{
    Error, Result, Store,
    execution::{self, Lease},
    verification::{self, Decision, Next},
};
use zeekagent_tools::{Mode, Surface};
use zeekagent_verification::{ReadinessEntry, digest, parse_submission, submission_schema};
mod composition;
mod configured;
mod criteria;
mod gap;
mod journal;
mod offers;
mod prompt;
mod workflow;
pub(crate) use workflow::review as workflow;
#[cfg(test)]
pub(crate) mod tests;

pub(crate) use verification::CaptureScope as Scope;

pub(crate) trait ReviewHost: Send + Sync {
    fn suite_validation(&self) -> bool {
        false
    }

    fn tools(&self, _lease: &Lease) -> BTreeSet<String> {
        [
            "read_file",
            "list_directory",
            "search_files",
            "search_content",
        ]
        .into_iter()
        .map(String::from)
        .collect()
    }
    fn snapshot(&self, lease: Arc<Lease>) -> impl Future<Output = Result<Scope>> + Send;
    fn generate(
        &self,
        lease: Arc<Lease>,
        invocation: &str,
        request: &ModelRequest,
        key: &str,
        cancel: &Cancellation,
    ) -> impl Future<Output = Result<ModelResponse>> + Send;
    fn inspect(
        &self,
        lease: Arc<Lease>,
        invocation: &str,
        tool: &ToolCall,
        key: &str,
        cancel: &Cancellation,
    ) -> impl Future<Output = Result<Value>> + Send;
}

fn invalid() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The verification workflow is no longer current.",
    )
}

async fn resolve(
    host: &impl ReviewHost,
    store: &Store,
    lease: Arc<Lease>,
    actor: &str,
    entry: Option<&ReadinessEntry>,
) -> Result<Materialized> {
    let scope = host.snapshot(lease.clone()).await?;
    let req = call(store, "prepareReview");
    let actor = actor.to_owned();
    let bound_path = entry.map(|pin| pin.path().to_owned());
    let selected = store
        .write(move |db| {
            let mut requirements = verification::required_for_run(db, &req, &lease)?;
            if let Some(path) = bound_path {
                if !scope.readable.contains(&path) {
                    return Err(invalid());
                }
                requirements.cli_entry = Some(path);
            }
            verification::prepare(
                db,
                &req,
                &lease,
                &ReviewRequest {
                    invocation_id: actor,
                    snapshot_id: scope.snapshot_id,
                    environment_digest: scope.environment_digest,
                    policy_digest: scope.policy_digest,
                    capture_digest: scope.capture_digest,
                    readable: scope.readable,
                    requirements,
                },
            )
        })
        .await?;
    let view = selected.inspect(store).await?;
    if entry.is_some() && view.plan().readiness_entry().as_ref() != entry {
        return Err(invalid());
    }
    Ok(view)
}

fn context(view: &Materialized) -> String {
    let plan = view.plan();
    let key = plan.evidence_key(&json!([
        plan.scope,
        plan.strategy,
        plan.observer,
        plan.owner,
        plan.snapshot.manifest.digest(),
        plan.snapshot.policy_digest,
        plan.snapshot.environment_digest,
        plan.snapshot.capture_digest,
        plan.readable,
        plan.passages,
        plan.criteria,
        plan.coverage,
        plan.changed_paths
    ]));
    match view.project_fingerprint() {
        Some(policy) => digest(&json!(["review-project/1", key, policy])),
        None => key,
    }
}

async fn conclude(
    store: &Store,
    lease: Arc<Lease>,
    view: Materialized,
    proposal: Value,
    finish: bool,
) -> Result<Decision> {
    let id = view.plan().observer.invocation_id.clone();
    let result = tokio::task::spawn_blocking(move || view.evaluate(proposal))
        .await
        .map_err(|_| invalid())??;
    let req = call(store, "recordReview");
    store.write(move |db|{
        let decision=verification::record(db,&req,&lease,&result)?;
        if finish{
            let report=result.assessment();
            let details=json!({"version":report.version,"status":report.status,"issues":report.reasons()});
            execution::finish_invocation(db,&req,&lease,&id,"succeeded",None,Some(details))?;
        }
        Ok(decision)
    }).await
}

async fn ask(
    host: &impl ReviewHost,
    store: &Store,
    lease: Arc<Lease>,
    view: &Materialized,
    cancel: &Cancellation,
) -> Result<Value> {
    let mut journal = journal::Journal::new(
        store,
        lease.clone(),
        view,
        offers::Origin::Workspace,
        cancel,
    );
    let checks = configured::commands(host, &lease, view, &mut journal).await?;
    if view.project_only() {
        return Ok(Value::Null);
    }
    if checks.failed || view.blocked_project_review() {
        return Ok(prompt::block(
            "The host evaluates project checks from their sealed command receipts.",
        ));
    }
    let tools = prompt::allowed(host, &lease, view);
    let initial = view
        .task_start(store, call(store, "initialObservation"), lease.clone())
        .await?;
    let changes = if host.tools(&lease).contains("read_file")
        && view.project_tools().is_none_or(|t| t.contains("read_file"))
    {
        view.test_changes(store, call(store, "testRevisions"), lease.clone())
            .await?
    } else {
        None
    };
    let mut request = journal.request(&tools, initial, changes);
    if let Some(blocked) = composition::prepare(host, view, &mut journal, &mut request).await? {
        return Ok(blocked);
    }
    checks.include(view, &mut request.model);
    let submitted = inspect(host, tools, request, &mut journal).await?;
    gap::identify(host, store, view, &mut journal, submitted, cancel).await
}

pub(crate) async fn module(
    host: &impl ReviewHost,
    store: &Store,
    lease: Arc<Lease>,
    work: &zeekagent_storage::delegations::pipeline::Review,
    view: &Materialized,
    cancel: &Cancellation,
) -> Result<Value> {
    let available = host
        .tools(&lease)
        .intersection(work.tools())
        .cloned()
        .collect::<BTreeSet<_>>();
    let tools = Surface::new(Mode::Standard, available.clone(), available)
        .with_tool_timeout(lease.configuration["limits"]["tool_timeout_seconds"].as_u64());
    let mut journal =
        journal::Journal::new(store, lease, view, offers::Origin::Module(work), cancel);
    if let Some(selected) = work.command() {
        if let Some(args) = selected.as_object() {
            let tool = ToolCall {
                call_id: "module_validation".into(),
                name: "run_validation".into(),
                arguments: args.clone(),
            };
            journal.inspect(host, &tools, &tool).await?;
        }
        // The store derives the verdict from the issued process, never from
        // a generated explanation of the command output.
        return Ok(Value::Null);
    }
    let mut request = journal.request(&tools, None, None);
    if let Some(approved) = work.instructions() {
        request
            .model
            .messages
            .insert(0, Message::System(approved.into()));
    }
    inspect(host, tools, request, &mut journal).await
}

async fn inspect(
    host: &impl ReviewHost,
    tools: Surface,
    mut request: prompt::Request,
    journal: &mut journal::Journal<'_>,
) -> Result<Value> {
    loop {
        let calls = match journal.generate(host, &request).await? {
            journal::Answer::Terminal(value) => return Ok(value),
            journal::Answer::Calls { calls } => calls,
        };
        if calls
            .iter()
            .any(|c| matches!(c.name.as_str(), prompt::SUBMIT | prompt::BLOCKED))
        {
            return Ok(if calls.len() == 1 {
                prompt::report(&calls[0])
                    .unwrap_or_else(|_| prompt::block("The verification result was incomplete."))
            } else {
                prompt::block("A report cannot cite a tool call that has not yet executed.")
            });
        }
        request.model.messages.push(Message::Assistant {
            text: String::new(),
            calls: calls.clone(),
        });
        for call in calls {
            let Some(reply) = journal.inspect(host, &tools, &call).await? else {
                return Ok(prompt::block("The same check produced no new evidence."));
            };
            request.model.messages.push(reply);
        }
    }
}

async fn independent(
    host: &impl ReviewHost,
    store: &Store,
    lease: Arc<Lease>,
    parent: &str,
    cancel: &Cancellation,
) -> Result<Decision> {
    let req = call(store, "admitReview");
    let owner = lease.clone();
    let source = parent.to_owned();
    let admission = store
        .write(move |db| verification::review_admission(db, &req, &owner, &source))
        .await?;
    let actor = admission.snapshot["id"].as_str().ok_or_else(invalid)?;
    if admission.snapshot["status"] != "running" {
        return Err(invalid());
    }
    let review = resolve(host, store, lease.clone(), actor, None).await?;
    let expected = context(&review);
    let submitted = ask(host, store, lease.clone(), &review, cancel).await?;
    drop(review);
    if cancel.cancelled() {
        return Err(invalid());
    }
    // A second real snapshot also fences path, generation, authority, inputs,
    // model policy and execution environment changed during the review.
    let current = resolve(host, store, lease.clone(), actor, None).await?;
    if context(&current) != expected {
        return Err(invalid());
    }
    match conclude(store, lease.clone(), current, submitted, true).await {
        Err(e) if e.status == 422 => {
            let fresh = resolve(host, store, lease.clone(), actor, None).await?;
            if context(&fresh) != expected {
                return Err(invalid());
            }
            conclude(store, lease, fresh, prompt::block(&e.message), true).await
        }
        other => other,
    }
}

#[derive(Debug, PartialEq, Eq)]
pub(crate) enum Review {
    NotSelected,
    EntryIncomplete(zeekagent_verification::ReadinessGap, Option<ReadinessEntry>),
    Decided(Decision),
}

pub(crate) async fn review(
    host: &impl ReviewHost,
    store: &Store,
    lease: Arc<Lease>,
    cursor: &Cursor,
    cancel: &Cancellation,
    report: Option<Value>,
) -> Result<Review> {
    if cancel.cancelled() {
        return Err(invalid());
    }
    let parent = cursor.actor();
    let initial = resolve(host, store, lease.clone(), parent, cursor.readiness_entry()).await?;
    if initial.plan().report_limit().is_some() {
        let blocked = prompt::block(
            "The report format cannot represent every required observation or path. All changes were preserved.",
        );
        let report = report
            .filter(|value| value["status"] == "failed")
            .unwrap_or(blocked);
        return Ok(Review::Decided(
            conclude(store, lease, initial, report, false).await?,
        ));
    }
    if initial.skip_project_review() {
        return Ok(Review::NotSelected);
    }
    let initial = if cursor.readiness_available()
        && host.suite_validation()
        && report.as_ref().is_none_or(|v| v["status"] == "passed")
    {
        let (view, missing) = initial
            .readiness(store, call(store, "checkEntryReadiness"), lease.clone())
            .await?;
        if cancel.cancelled() {
            return Err(invalid());
        }
        if let Some(gap) = missing {
            return Ok(Review::EntryIncomplete(gap, view.plan().readiness_entry()));
        }
        view
    } else {
        initial
    };
    let (view, report, existing) = store
        .read(move |db| {
            let prior = initial.checked_submission(db, report.as_ref())?;
            Ok((initial, report, prior))
        })
        .await?;
    let mut decision = if let Some(previous) = existing {
        previous
    } else {
        let proposal = report.unwrap_or_else(|| {
            prompt::block("A structured decision is still required for this assignment.")
        });
        conclude(store, lease.clone(), view, proposal, false).await?
    };
    while matches!(
        decision.next,
        Next::IndependentReview
            | Next::FinalReadOnlyReview
            | Next::CollectReferences
            | Next::CorrectHarness
            | Next::CheckMissing
    ) {
        if cancel.cancelled() {
            return Err(invalid());
        }
        // A reviewer may itself run tools. Keep its state separate from the
        // caller's handoff, without detaching it from the current cancellation.
        decision = Box::pin(independent(host, store, lease.clone(), parent, cancel)).await?;
    }
    Ok(Review::Decided(decision))
}
