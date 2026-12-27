//! Local absolute paths are prepared separately from the session worktree.
//! Never reinterpret an edited host request as an automatic relative one.
use super::*;
use std::path::Path;

pub(super) fn selected(job: &Job, request: &Request) -> bool {
    matches!(
        request.name.as_str(),
        "read_file"
            | "list_directory"
            | "search_files"
            | "search_content"
            | "write_file"
            | "edit_file"
            | "delete_file"
    ) && (job.owner.workspace_id.is_none()
        || request.arguments["path"]
            .as_str()
            .is_some_and(|v| Path::new(v).is_absolute()))
}

pub(super) async fn recovery(
    store: &Store,
    job: &Job,
    request: Request,
) -> Result<(Request, Option<effects::external::Confirmed>)> {
    if job.read_only
        || job.suite_source.is_some()
        || !matches!(
            request.name.as_str(),
            "write_file" | "edit_file" | "delete_file"
        )
        || !selected(job, &request)
    {
        return Ok((request, None));
    }
    let owner = job.owner.clone();
    let actor = job.invocation.clone();
    let key = job.key.clone();
    store
        .read(move |db| {
            let prior = effects::external::confirmed(db, &owner, &actor, &key, &request)?;
            Ok((request, prior))
        })
        .await
}

/// The caller's original proposal remains on the cursor. Consume its
/// confirmation and publish a tool message without preparing another write.
pub(super) async fn deliver(
    store: &Store,
    frame: Frame,
    tool: ToolCall,
    name: String,
    receipt: effects::external::Confirmed,
) -> Result<Option<Frame>> {
    let req = call(store, "deliverConfirmedFile");
    store
        .write(move |db| {
            frame.cursor.verify(&tool).map_err(|_| invalid())?;
            let (attempt, result) = receipt.deliver(
                db,
                &req,
                &frame.owner,
                &frame.invocation,
                &tool.call_id,
                &tool.name,
            )?;
            tools::publish(
                db,
                &req,
                frame,
                &tool,
                &attempt,
                Observation::success(&name, result),
            )
        })
        .await
}

pub(super) async fn prepare(
    store: &Store,
    job: &Job,
    request: Request,
) -> Result<(Prepared, effects::ReviewedCall)> {
    if job.read_only || job.suite_source.is_some() {
        return Err(denied("This actor cannot request external file access."));
    }
    let req = call(store, "prepareExternalFile");
    let owner = job.owner.clone();
    let actor = job.invocation.clone();
    let key = job.key.clone();
    let (review, subject, revision) = store
        .read(move |db| effects::external::preflight(db, &req, &owner, &actor, &key, &request))
        .await?;
    let workspace = job.owner.workspace_id.clone();
    let context = json!({"mode":"trusted_local","working_copy_id":null});
    tokio::task::spawn_blocking(move || {
        let reviewed = review.request();
        let path = reviewed.arguments["path"].as_str().ok_or_else(invalid)?;
        let failed = |e: native::Error| Error::new(422, "invalid_request", &reason(&e));
        let selected = native::ExternalTarget::bind(&reviewed.name, path).map_err(failed)?;
        let raw = files::translate(reviewed, path, None).map_err(failed)?;
        let program = Executor::prepare_external(&subject, &selected, raw).map_err(failed)?;
        let target = selected.descriptor(workspace.as_deref());
        let mut arguments = files::normalized(reviewed);
        arguments["path"] = target["path"].clone();
        let plan = Prepared {
            plan: Engine::Native(program),
            request: Request {
                name: reviewed.name.clone(),
                arguments,
            },
            context,
            target,
            revision,
        };
        Ok((plan, review))
    })
    .await
    .map_err(|_| invalid())?
}
