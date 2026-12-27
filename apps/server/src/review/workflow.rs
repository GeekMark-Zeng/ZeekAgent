//! Workflow checks use the isolated reviewer and its live inspection journal.
//! Only the selected node's assignment enters this review.
use super::*;
use verification::{Evaluated, workflow::Assignment};
use zeekagent_storage::workflows::Work;

async fn resolve(
    host: &impl ReviewHost,
    store: &Store,
    lease: Arc<Lease>,
    task: &Assignment,
) -> Result<Materialized> {
    let scope = host.snapshot(lease.clone()).await?;
    let req = call(store, "prepareWorkflowCheck");
    let task = task.clone();
    let selected = store
        .write(move |db| {
            task.prepare(
                db,
                &req,
                &lease,
                &ReviewRequest {
                    invocation_id: task.invocation().into(),
                    snapshot_id: scope.snapshot_id,
                    environment_digest: scope.environment_digest,
                    policy_digest: scope.policy_digest,
                    capture_digest: scope.capture_digest,
                    readable: scope.readable,
                    requirements: task.requirements().clone(),
                },
            )
        })
        .await?;
    selected.inspect(store).await
}

async fn ask(
    host: &impl ReviewHost,
    store: &Store,
    lease: Arc<Lease>,
    task: &Assignment,
    view: &Materialized,
    cancel: &Cancellation,
) -> Result<Value> {
    let mut journal = journal::Journal::new(
        store,
        lease.clone(),
        view,
        offers::Origin::Workflow(task),
        cancel,
    );
    let checks = configured::commands(host, &lease, view, &mut journal).await?;
    if view.project_only() {
        return Ok(Value::Null);
    }
    if checks.failed || view.blocked_project_review() || view.plan().report_limit().is_some() {
        return Ok(prompt::block(
            "A required workflow check could not be completed.",
        ));
    }
    let tools = prompt::allowed(host, &lease, view);
    let mut request = journal.request(&tools, None, None);
    checks.include(view, &mut request.model);
    inspect(host, tools, request, &mut journal).await
}

pub(crate) async fn review(
    host: &impl ReviewHost,
    store: &Store,
    lease: Arc<Lease>,
    work: &Work,
    output: &Value,
    cancel: &Cancellation,
) -> Result<Option<Evaluated>> {
    let req = call(store, "admitWorkflowCheck");
    let work = work.clone();
    let candidate = output.clone();
    let owner = lease.clone();
    let selected = store
        .write(move |db| verification::workflow::admit(db, &req, &owner, &work, &candidate))
        .await?;
    let Some(task) = selected else {
        return Ok(None);
    };
    let initial = resolve(host, store, lease.clone(), &task).await?;
    let expected = context(&initial);
    let proposal = ask(host, store, lease.clone(), &task, &initial, cancel).await?;
    drop(initial);
    for report in [
        proposal,
        prompt::block("The submitted workflow evidence was incomplete."),
    ] {
        if cancel.cancelled() {
            return Err(invalid());
        }
        let current = resolve(host, store, lease.clone(), &task).await?;
        if context(&current) != expected {
            return Err(invalid());
        }
        match tokio::task::spawn_blocking(move || current.evaluate(report))
            .await
            .map_err(|_| invalid())?
        {
            Err(e) if e.status == 422 => continue,
            answer => return answer.map(Some),
        }
    }
    Err(invalid())
}
