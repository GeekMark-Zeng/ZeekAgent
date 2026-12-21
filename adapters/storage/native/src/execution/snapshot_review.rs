//! One checked read-only capture protocol for change sets and historical
//! comparison. The process adapter never sees a caller-supplied path.
use super::*;
use crate::{Error, effects};
use zeekagent_models::client::Cancellation;

#[derive(Clone)]
pub(crate) enum Source {
    Job(Box<JobLease>),
}

#[derive(Clone)]
pub(crate) struct Capture {
    pub(crate) source: Source,
    pub(crate) id: String,
    pub(crate) epoch: String,
}
pub(crate) struct Review {
    pub(crate) capture: Capture,
    pub(crate) prepared: PreparedCopy,
    pub(crate) manifest: Value,
}

impl Capture {
    pub(crate) fn target(&self, db: &Connection) -> Result<CopyTarget> {
        let mut call = Call::new("review");
        call.epoch = self.epoch.clone();
        let mut current = match &self.source {
            Source::Job(lease) => {
                let mut target =
                    capture_target(db, &call, effects::Owner::Job(lease), CaptureStage::Current)?;
                if lease.kind!="changeset" || lease.payload["permission_revision"]!=target.permission_revision
                    || lease.payload["working_copy_id"]!=target.working_copy_id
                    || !db.prepare_cached(
                        "SELECT 1 FROM zeek_working_copies WHERE id=? AND json_extract(snapshot_json,'$.base_snapshot_id')=?"
                    )?.exists([&target.working_copy_id,field(&lease.payload,"base_snapshot_id")?])?{
                    return Err(mismatch());
                }
                target.snapshot_id.clone_from(&self.id);
                target
            }
        };
        if let Some(patch)=db.prepare_cached(
            "SELECT json_extract(body,'$.working_copies.exclude') FROM zeek_workspace_settings WHERE workspace_id=?"
        )?.query_row([&current.workspace_id],|r|r.get::<_,Option<String>>(0)).optional()?.flatten(){
            let added:Vec<String>=serde_json::from_str(&patch)?;
            let exclude=current.settings["exclude"].as_array_mut().ok_or_else(mismatch)?;
            for entry in added{if !exclude.iter().any(|s|*s==entry){exclude.push(json!(entry));}}
        }
        Ok(current)
    }
}

impl Review {
    pub(crate) fn verify(&self, db: &Connection) -> Result<()> {
        if self.capture.target(db)? != self.prepared.target {
            return Err(mismatch());
        }
        verified_root(&self.prepared.target)
    }

    pub(crate) fn reference(&self) -> &Value {
        &self.prepared.metadata["manifest"]
    }

    pub(crate) fn publish(
        &self,
        db: &Connection,
        req: &Call,
        kind: &str,
        owner: &str,
    ) -> Result<()> {
        self.verify(db)?;
        let target = &self.prepared.target;
        insert_snapshot(db, &self.prepared)?;
        db.execute(
            "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
            VALUES('snapshot',?,?,?,'Frozen comparison')",
            [&self.capture.id, kind, owner],
        )?;
        crate::conversations::forks::boundaries::confirm(
            db,
            &target.session_id,
            &target.working_copy_id,
            &target.snapshot_id,
            &req.now,
        )?;
        Ok(())
    }
}

#[cfg(windows)]
pub(crate) async fn read(store: &Store, capture: Capture, stop: &Cancellation) -> Result<Review> {
    let view = store.view.clone();
    let commits = store.subscribe();
    let cancellation = zeekagent_processes::StopToken::default();
    let signal = cancellation.clone();
    let mut worker = tokio::task::spawn_blocking(move || run(view, commits, capture, signal));
    tokio::select! {
        biased;
        _=stop.wait()=>{cancellation.cancel();let _=worker.await;Err(mismatch())}
        value=&mut worker=>value.map_err(|_|Error::unavailable())?
    }
}

#[cfg(windows)]
fn run(
    view: crate::store::ReadView,
    commits: crate::CommitSignal,
    capture: Capture,
    stop: zeekagent_processes::StopToken,
) -> Result<Review> {
    use std::{io, time::SystemTime};
    use zeekagent_processes::{Authority, Binding, Decision, FileScope, HardLimit, Worktree};
    let runtime = tokio::runtime::Handle::current();
    let target = || {
        let selected = capture.clone();
        runtime.block_on(view.read(move |db| selected.target(db)))
    };
    let mut previous = commits.snapshot();
    let original = target()?;
    let image = std::env::current_exe().map_err(|_| Error::unavailable())?;
    let tree = Worktree {
        workspace_id: original.workspace_id.clone(),
        root: original.root_path.clone(),
        identity: serde_json::from_value(original.root_identity.clone())?,
        scope: FileScope::default(),
        denied: vec![
            view.directory().to_owned(),
            image.parent().ok_or_else(Error::unavailable)?.to_owned(),
        ],
    };
    let timeout = zeekagent_processes::capture_settings(&original.settings)
        .map_err(|_| mismatch())?
        .timeout;
    let generation = match &capture.source {
        Source::Job(lease) => lease.attempt,
    };
    let auth = Authority {
        binding: Binding {
            workspace_id: tree.workspace_id.clone(),
            session_id: original.session_id.clone(),
            run_id: original
                .run_id
                .as_ref()
                .or(original.job_id.as_ref())
                .ok_or_else(mismatch)?
                .clone(),
            operation_id: capture.id.clone(),
            database_generation: effects::database_generation(&capture.epoch)?,
            run_generation: generation.try_into().map_err(|_| mismatch())?,
            permission_revision: original.permission_revision,
            lease_token: original.worker_token.clone(),
        },
        expires_at: SystemTime::now()
            .checked_add(timeout)
            .ok_or_else(mismatch)?,
        automatic: PermissionLevel::WorkspaceReadonly,
        limits: vec![HardLimit {
            source: "history_review".into(),
            permission: PermissionLevel::WorkspaceReadonly,
            allowed_tools: Some(["run_validation".into()].into()),
        }],
    };
    let action = tree
        .capture(&original.settings, None, false)
        .map_err(|_| mismatch())?;
    let Decision::Allow(grant) = auth.decide(action.action()) else {
        return Err(mismatch());
    };
    let frozen = action
        .capture(grant, &stop, || {
            let current = commits.snapshot();
            if current != previous {
                previous = current;
                if target().map_err(io::Error::other)? != original {
                    return Err(io::ErrorKind::PermissionDenied.into());
                }
            }
            Ok(auth.clone())
        })
        .map_err(|_| mismatch())?;
    if frozen.workspace_identity() != tree.identity
        || frozen.workspace_id() != tree.workspace_id
        || target()? != original
    {
        return Err(mismatch());
    }
    let manifest = serde_json::to_value(frozen.manifest())?;
    let mut sink = prepare_view(&view, original, manifest.clone(), frozen.digest())?;
    frozen
        .visit_files(&auth.binding, |entry, bytes| {
            if stop.is_cancelled() {
                return Err(io::ErrorKind::Interrupted.into());
            }
            sink.file(&entry.path, bytes).map_err(io::Error::other)
        })
        .map_err(|_| mismatch())?;
    Ok(Review {
        capture,
        prepared: sink.finish()?,
        manifest,
    })
}

#[cfg(not(windows))]
pub(crate) async fn read(
    _store: &Store,
    _capture: Capture,
    _stop: &Cancellation,
) -> Result<Review> {
    Err(Error::unavailable())
}
