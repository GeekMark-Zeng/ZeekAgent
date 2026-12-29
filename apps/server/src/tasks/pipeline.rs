//! A module inspection runs in its own read-only invocation. Only the
//! ordinary parent file broker can materialize a reviewed child delivery.
use super::*;
use crate::review::{self, ReviewHost};
use delegations::pipeline as ledger;

async fn observe(
    host: &impl TaskHost,
    store: &Store,
    lease: &Arc<Lease>,
    actor: &str,
) -> Result<ledger::View> {
    let capture = host.module_capture(lease.clone()).await?;
    ledger::inspect(store, lease.clone(), actor, capture).await
}
async fn issue(
    store: &Store,
    lease: Arc<Lease>,
    profile: ledger::View,
    action: Request,
) -> Result<Value> {
    let req = call(store, "recordModuleAction");
    store
        .write(move |db| ledger::command(db, &req, &lease, &profile, &action.command()))
        .await
}

pub(super) async fn child_publish(
    host: &impl TaskHost,
    store: &Store,
    lease: &Arc<Lease>,
    child: &Child,
    args: Value,
    key: String,
) -> Result<Value> {
    let action = Request {
        parent: child.invocation().into(),
        name: "publish_module_delivery".into(),
        arguments: args,
        key,
    };
    let profile = observe(host, store, lease, child.invocation()).await?;
    issue(store, lease.clone(), profile, action).await
}

async fn material(
    store: &Store,
    lease: &Arc<Lease>,
    work: &ledger::Review,
) -> Result<zeekagent_storage::verification::module::Observed> {
    let req = call(store, "inspectModuleEvidence");
    let actor = work.clone();
    let owner = lease.clone();
    store
        .read(move |db| ledger::material(db, &req, &owner, &actor))
        .await?
        .inspect(store)
        .await
}

async fn inspect_one(
    host: &(impl TaskHost + ReviewHost),
    store: &Store,
    lease: &Arc<Lease>,
    work: ledger::Review,
    stop: &Cancellation,
) -> Result<Value> {
    let initial = material(store, lease, &work).await?;
    let result =
        review::module(host, store, lease.clone(), &work, initial.evidence(), stop).await?;
    if stop.cancelled() {
        return Err(invalid());
    }
    drop(initial);
    let evaluation = match material(store, lease, &work).await?.decide(result) {
        Err(e) if e.status == 422 => {
            let blocked = json!({"status":"blocked","summary":"The proposed evidence could not be verified.",
                "process_ids":[],"dependency_paths":[],"affected_paths":[],"findings":[],"acceptance_items":[]});
            material(store, lease, &work).await?.decide(blocked)?
        }
        value => value?,
    };
    let current = observe(host, store, lease, work.parent()).await?;
    let req = call(store, "commitModuleReview");
    let owner = lease.clone();
    store
        .write(move |db| ledger::settle(db, &req, &owner, &current, &work, evaluation))
        .await
}

async fn drain(
    host: &(impl TaskHost + ReviewHost),
    store: &Store,
    lease: &Arc<Lease>,
    actor: &str,
    stop: &Cancellation,
) -> Result<()> {
    // Each pass can schedule only a distinct eligible scope. Retrying an
    // unchanged failed check requires a separate explicit user/parent action.
    for _ in 0..128 {
        if stop.cancelled() {
            return Err(invalid());
        }
        let profile = observe(host, store, lease, actor).await?;
        let req = call(store, "admitModuleReview");
        let owner = lease.clone();
        let parent = actor.to_owned();
        let Some(work) = store
            .write(move |db| ledger::next(db, &req, &owner, &profile, &parent))
            .await?
        else {
            return Ok(());
        };
        if inspect_one(host, store, lease, work, stop).await?["status"] == "stale" {
            break;
        }
    }
    Ok(())
}

async fn integrate(
    host: &impl TaskHost,
    store: &Store,
    lease: &Arc<Lease>,
    action: &Request,
    stop: &Cancellation,
) -> Result<()> {
    let id = action.arguments["module_id"].as_str().ok_or_else(invalid)?;
    let version = action.arguments["version"].as_u64().ok_or_else(invalid)?;
    let live = host.snapshot(lease.clone()).await?;
    let Some(plan) =
        ledger::prepare_merge(store, lease.clone(), &action.parent, id, version, &live).await?
    else {
        return Ok(());
    };
    for (key, tool) in plan.calls() {
        if stop.cancelled() {
            return Err(invalid());
        }
        let result = host
            .inspect(lease.clone(), &action.parent, tool, key, stop)
            .await?;
        if result.get("error").is_some_and(|e| !e.is_null()) {
            return Err(invalid());
        }
    }
    let req = call(store, "integrateModule");
    let owner = lease.clone();
    store
        .write(move |db| delegations::accept(db, &req, &owner, plan))
        .await?;
    Ok(())
}

pub(crate) async fn module_tool(
    host: &(impl TaskHost + ReviewHost),
    store: &Store,
    lease: Arc<Lease>,
    command: delegations::Command<'_>,
    stop: &Cancellation,
) -> Result<Value> {
    if stop.cancelled() {
        return Err(invalid());
    }
    let action = Request {
        parent: command.parent.into(),
        name: command.name.into(),
        arguments: command.arguments.clone(),
        key: command.key.into(),
    };
    let parent = command.parent;
    let replay = action.clone();
    let owner = lease.clone();
    let req = call(store, "checkModuleReceipt");
    let old = store
        .read(move |db| delegations::prior(db, &req, &owner, &replay.command()))
        .await?;
    if old.is_none() && command.name == "accept_module_delivery" {
        drain(host, store, &lease, parent, stop).await?;
        integrate(host, store, &lease, &action, stop).await?;
    }
    let result = if let Some(receipt) = old {
        receipt
    } else {
        let profile = observe(host, store, &lease, parent).await?;
        let issued = issue(store, lease.clone(), profile, action).await?;
        if command.name == "repair_module_deliveries" {
            super::children::wake_parent();
        }
        issued
    };
    if matches!(
        command.name,
        "publish_module_delivery" | "accept_module_delivery" | "get_module_pipeline"
    ) {
        drain(host, store, &lease, parent, stop).await?;
    }
    if command.name == "get_module_pipeline" {
        let after = Request {
            parent: parent.into(),
            name: command.name.into(),
            arguments: json!({}),
            key: format!("{}:checked", command.key),
        };
        let profile = observe(host, store, &lease, parent).await?;
        return issue(store, lease, profile, after).await;
    }
    Ok(result)
}
