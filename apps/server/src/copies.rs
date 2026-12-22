//! Capture under the registering job's authorizations and publish only after
//! the original session, project identity, profile and worker still match.
use super::workers::call;
use serde_json::json;
use std::{io, path::PathBuf, sync::Arc, time::SystemTime};
use tokio::sync::watch;
use zeekagent_processes::{
    Authority, Binding, Decision, FileScope, HardLimit, PermissionLevel, StopToken, Worktree,
    capture_settings,
};
use zeekagent_storage::{
    Error, Result, Store, effects,
    execution::{self, CopyTarget, JobLease, PreparedCopy},
};

pub fn protected(store: &Store) -> Result<Vec<PathBuf>> {
    let image = std::env::current_exe().map_err(|_| Error::unavailable())?;
    Ok(vec![
        store.directory().into(),
        image.parent().ok_or_else(Error::unavailable)?.into(),
    ])
}

fn conflict() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The workspace identity, authorized files or permissions changed.",
    )
}

fn capture(store: Arc<Store>, lease: &JobLease, stop: StopToken) -> Result<PreparedCopy> {
    let mut commits = store.subscribe();
    let handle = tokio::runtime::Handle::current();
    let target = || -> Result<CopyTarget> {
        let req = call(&store, "copyTarget");
        let job = lease.clone();
        handle.block_on(store.read(move |db| execution::copy_target(db, &req, &job)))
    };
    let expected = target()?;
    store.require_project_root(&expected.root_path)?;
    let tree = Worktree {
        workspace_id: expected.workspace_id.clone(),
        root: expected.root_path.clone(),
        identity: serde_json::from_value(expected.root_identity.clone())?,
        denied: protected(&store)?,
        scope: FileScope::default(),
    };
    let timeout = capture_settings(&expected.settings)
        .map_err(|_| conflict())?
        .timeout;
    let auth = Authority {
        binding: Binding {
            database_generation: effects::database_generation(&lease.epoch)?,
            run_generation: lease.attempt.try_into().map_err(|_| conflict())?,
            lease_token: lease.token.clone(),
            session_id: expected.session_id.clone(),
            workspace_id: expected.workspace_id.clone(),
            run_id: lease.job_id.clone(),
            operation_id: expected.snapshot_id.clone(),
            permission_revision: expected.permission_revision,
        },
        expires_at: SystemTime::now()
            .checked_add(timeout)
            .ok_or_else(conflict)?,
        automatic: PermissionLevel::WorkspaceReadonly,
        limits: vec![HardLimit {
            source: "working_copy".into(),
            permission: PermissionLevel::WorkspaceReadonly,
            allowed_tools: Some(["run_validation".to_string()].into()),
        }],
    };
    let source = tree
        .capture(&expected.settings, None, false)
        .map_err(|_| conflict())?;
    let Decision::Allow(grant) = auth.decide(source.action()) else {
        return Err(conflict());
    };
    let frozen = source
        .capture(grant, &stop, || {
            if commits.has_changed().map_err(io::Error::other)? {
                commits = store.subscribe();
                if target().map_err(io::Error::other)? != expected {
                    return Err(io::ErrorKind::PermissionDenied.into());
                }
            }
            Ok(auth.clone())
        })
        .map_err(|_| conflict())?;
    if frozen.workspace_identity() != tree.identity
        || frozen.workspace_id() != tree.workspace_id
        || target()? != expected
    {
        return Err(conflict());
    }
    let mut sink = execution::prepare_copy(
        &store,
        expected,
        serde_json::to_value(frozen.manifest())?,
        frozen.digest(),
    )?;
    frozen
        .visit_files(&auth.binding, |entry, bytes| {
            if stop.is_cancelled() {
                return Err(io::ErrorKind::Interrupted.into());
            }
            sink.file(&entry.path, bytes).map_err(io::Error::other)
        })
        .map_err(|_| conflict())?;
    sink.finish()
}

pub async fn execute(
    store: Arc<Store>,
    lease: JobLease,
    mut shutdown: watch::Receiver<bool>,
) -> Result<()> {
    let stop = StopToken::default();
    let owner = lease.clone();
    let database = store.clone();
    let signal = stop.clone();
    let mut task = tokio::task::spawn_blocking(move || capture(database, &owner, signal));
    let result = tokio::select! {
        biased;
        _=async{let _=shutdown.wait_for(|stop|*stop).await;}=>{stop.cancel();task.await},
        value=&mut task=>value
    }
    .map_err(|_| Error::outstanding())?;
    let mut req = call(&store, "finishWorkingCopy");
    if *shutdown.borrow() {
        // Only the startup owner may restart the capture. It is a read-only
        // job and pending immutable bytes have no public references.
        return Ok(());
    }
    let outcome = match result {
        Ok(prepared) => {
            let worker = lease.clone();
            store
                .schedule(zeekagent_storage::Priority::Ready, move |db| {
                    req.now = zeekagent_storage::utc_now();
                    execution::complete_copy(db, &req, &worker, &prepared)
                })
                .await
        }
        Err(e) => Err(e),
    };
    if let Err(e) = outcome {
        if e.code == "operation_result_unknown" {
            return Err(e);
        }
        let req = call(&store, "rejectWorkingCopy");
        store
            .write(move |db| {
                execution::complete_job(
                    db,
                    &req,
                    &lease,
                    "failed",
                    serde_json::Value::Null,
                    vec![json!({"severity":"error","code":e.code,"message":e.message})],
                )?;
                Ok(())
            })
            .await?;
    }
    Ok(())
}
