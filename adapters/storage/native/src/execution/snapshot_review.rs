//! One checked read-only capture protocol for change sets and historical
//! comparison. The process adapter never sees a caller-supplied path.
use super::*;
use crate::{
    Error, effects,
    execution::{Lease, permission_revision, runs::Run},
};
use zeekagent_models::client::Cancellation;

#[derive(Clone)]
pub(crate) enum Source {
    Job(Box<JobLease>),
    Claimed(Box<Lease>),
    Replay {
        continuation: bool,
        run: String,
        version: i64,
        generation: i64,
        session_revision: i64,
        scope: String,
    },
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

/// A comparison-only read must never store newly observed workspace bytes.
pub(crate) struct Inspection {
    capture: Capture,
    target: CopyTarget,
    pub(crate) manifest: Value,
    pub(crate) digest: String,
}

impl Inspection {
    pub(crate) fn verify(&self, db: &Connection) -> Result<()> {
        if self.capture.target(db)? != self.target {
            return Err(mismatch());
        }
        verified_root(&self.target)
    }
}

impl Capture {
    pub(crate) fn target(&self, db: &Connection) -> Result<CopyTarget> {
        let mut call = Call::new("review");
        call.epoch = self.epoch.clone();
        let mut current = match &self.source {
            Source::Claimed(lease) => {
                let mut target =
                    capture_target(db, &call, effects::Owner::Run(lease), CaptureStage::Current)?;
                target.snapshot_id.clone_from(&self.id);
                target
            }
            Source::Job(lease) => {
                let mut target =
                    capture_target(db, &call, effects::Owner::Job(lease), CaptureStage::Current)?;
                if !matches!(lease.kind.as_str(),"changeset"|"git") || lease.payload["permission_revision"]!=target.permission_revision
                    || lease.payload["working_copy_id"]!=target.working_copy_id
                    || !db.prepare_cached(
                        "SELECT 1 FROM zeek_working_copies WHERE id=? AND json_extract(snapshot_json,'$.base_snapshot_id')=?"
                    )?.exists([&target.working_copy_id,field(&lease.payload,"base_snapshot_id")?])?{
                    return Err(mismatch());
                }
                target.snapshot_id.clone_from(&self.id);
                target
            }
            Source::Replay {
                continuation,
                run,
                version,
                generation,
                session_revision,
                scope,
            } => {
                let owner = Run::load(db, run)?;
                crate::execution::replay::guard(db, &owner)?;
                if *continuation {
                    owner.validate_binding(db)?;
                }
                owner.check_generation(*generation)?;
                if owner.version != *version {
                    return Err(mismatch());
                }
                let expected = crate::execution::legacy::preview_identity(db, &owner)?;
                let copy = owner.copy.as_deref().ok_or_else(mismatch)?;
                let workspace = owner.workspace.as_deref().ok_or_else(mismatch)?;
                let mut query=db.prepare_cached(
                    "SELECT w.canonical_root,w.root_identity,s.execution_mode,c.version,w.version
                     FROM zeek_sessions s JOIN zeek_workspaces w ON w.id=s.workspace_id
                     JOIN zeek_runs r ON r.session_id=s.id
                     JOIN zeek_working_copies c ON c.session_id=s.id AND c.workspace_id=w.id
                     WHERE s.id=?1 AND s.version=?2 AND c.id=?3 AND c.status='ready' AND r.id=?4
                       AND s.working_copy_id=c.id AND c.capture_job_id IS NULL
                       AND json_extract(c.snapshot_json,'$.root_path')=w.canonical_root
                       AND NOT EXISTS (SELECT 1 FROM zeek_workspace_job_owners WHERE workspace_id=w.id)
                       AND NOT EXISTS (SELECT 1 FROM zeek_sessions WHERE workspace_id=w.id AND active_run_id IS NOT NULL)
                       AND NOT EXISTS (SELECT 1 FROM zeek_operations o JOIN zeek_working_copies other
                          ON other.id=json_extract(o.snapshot_json,'$.execution_context.working_copy_id')
                          WHERE other.workspace_id=w.id AND o.status IN ('running','unknown'))
                       AND NOT EXISTS (SELECT 1 FROM zeek_processes p JOIN zeek_working_copies other
                          ON other.id=p.working_copy_id WHERE other.workspace_id=w.id AND p.status NOT IN ('exited','failed'))"
                )?;
                let mut rows = query.query(params![owner.session, session_revision, copy, run])?;
                let row = rows.next()?.ok_or_else(mismatch)?;
                let identity = serde_json::from_str::<Value>(&row.get::<_, String>(1)?)?;
                if expected != identity {
                    return Err(mismatch());
                }
                CopyTarget {
                    workspace_id: workspace.to_owned(),
                    session_id: owner.session.clone(),
                    working_copy_id: copy.to_owned(),
                    snapshot_id: self.id.clone(),
                    root_path: row.get::<_, String>(0)?.into(),
                    root_identity: identity,
                    settings: capture_settings(captures::constrained_settings(
                        db,
                        continuation.then_some(&owner.config["working_copies"]),
                    )?)?,
                    permission: PermissionLevel::WorkspaceReadonly,
                    permission_revision: permission_revision(db, &owner.session)?,
                    execution_mode: row.get(2)?,
                    epoch: self.epoch.clone(),
                    worker_token: scope.to_owned(),
                    job_id: None,
                    run_id: Some(owner.id),
                    generation: Some(owner.generation),
                    operation_id: None,
                    stage: "replay",
                    previous: None,
                    copy_version: row.get(3)?,
                    workspace_version: row.get(4)?,
                }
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

pub(crate) async fn read(store: &Store, capture: Capture, stop: &Cancellation) -> Result<Review> {
    let (observed, prepared) = scan(store, capture, stop, true).await?;
    Ok(Review {
        capture: observed.capture,
        prepared: prepared.ok_or_else(mismatch)?,
        manifest: observed.manifest,
    })
}

pub(crate) async fn inspect(
    store: &Store,
    capture: Capture,
    stop: &Cancellation,
) -> Result<Inspection> {
    Ok(scan(store, capture, stop, false).await?.0)
}

#[cfg(windows)]
async fn scan(
    store: &Store,
    capture: Capture,
    stop: &Cancellation,
    prepare: bool,
) -> Result<(Inspection, Option<PreparedCopy>)> {
    let view = store.view.clone();
    let commits = store.subscribe();
    let cancellation = zeekagent_processes::StopToken::default();
    let signal = cancellation.clone();
    let mut worker =
        tokio::task::spawn_blocking(move || run(view, commits, capture, signal, prepare));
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
    prepare: bool,
) -> Result<(Inspection, Option<PreparedCopy>)> {
    use std::{io, time::SystemTime};
    use zeekagent_processes::{Authority, Binding, Decision, FileScope, HardLimit, Worktree};
    let runtime = tokio::runtime::Handle::current();
    let target = || {
        let selected = capture.clone();
        runtime.block_on(view.read(move |db| selected.target(db)))
    };
    let mut previous = commits.snapshot();
    let original = target()?;
    view.require_project_root(&original.root_path)?;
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
        Source::Claimed(lease) => lease.generation,
        Source::Replay { generation, .. } => *generation,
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
    let observed = Inspection {
        capture,
        target: original,
        manifest,
        digest: frozen.digest().to_owned(),
    };
    if !prepare {
        return Ok((observed, None));
    }
    let mut sink = prepare_view(
        &view,
        observed.target.clone(),
        observed.manifest.clone(),
        frozen.digest(),
    )?;
    frozen
        .visit_files(&auth.binding, |entry, bytes| {
            if stop.is_cancelled() {
                return Err(io::ErrorKind::Interrupted.into());
            }
            sink.file(&entry.path, bytes).map_err(io::Error::other)
        })
        .map_err(|_| mismatch())?;
    Ok((observed, Some(sink.finish()?)))
}

#[cfg(not(windows))]
async fn scan(
    _store: &Store,
    _capture: Capture,
    _stop: &Cancellation,
    _prepare: bool,
) -> Result<(Inspection, Option<PreparedCopy>)> {
    Err(Error::unavailable())
}
