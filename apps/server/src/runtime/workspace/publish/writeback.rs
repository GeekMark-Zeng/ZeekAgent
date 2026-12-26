//! Preflight the entire output before issuing any write. Each committed
//! leaf has a separate intent, native grant and exact file receipt.
use super::*;
use command_snapshot::Publication;
use effects::Outcome as State;

pub(super) struct Checked {
    pub(super) files: native::Files,
    pub(super) digest: String,
    pub(super) changes: Vec<native::PublishedFile>,
}

pub(super) async fn inspect(
    source: &Live,
    target: &Target,
    output: native::CommandOutput,
    snapshot: String,
    stop: StopToken,
    publish: bool,
) -> Result<Checked> {
    let live = source.clone();
    let mut target_config = target.config.clone();
    target_config.snapshot_id = snapshot.clone();
    let files = target.tree.files().map_err(adapter_error)?;
    let (prepared, digest, changes) = tokio::task::spawn_blocking({
        let files = files.clone();
        move || {
            let manifest = output
                .capture(&stop, || live.authority())
                .map_err(adapter_error)?;
            let data = serde_json::to_value(&manifest)?;
            let digest = effects::digest(&data)?;
            let mut receiver = execution::prepare_copy(&live.store, target_config, data, &digest)?;
            output
                .visit(
                    &manifest,
                    &stop,
                    || live.authority(),
                    |entry, bytes| receiver.file(&entry.path, bytes).map_err(io::Error::other),
                )
                .map_err(adapter_error)?;
            let prepared = receiver.finish()?;
            let changes = if publish {
                output
                    .publication(&files, &manifest, &stop, || live.authority())
                    .map_err(adapter_error)
            } else {
                Ok(Vec::new())
            };
            Ok::<_, Error>((prepared, digest, changes))
        }
    })
    .await
    .map_err(|_| invalid())??;
    let owner = source.owner.clone();
    let operation = source.operation.clone();
    let req = call(&source.store, "recordPrivateCommandOutput");
    source
        .store
        .write(move |db| {
            effects::authority(db, &req, &owner, &operation)?;
            let actual = execution::complete_capture(db, &req, Owner::Run(&owner), &prepared)?;
            if actual["snapshot_id"] != snapshot {
                return Err(invalid());
            }
            command_snapshot::retain(db, &owner, &snapshot, Some(&operation))
        })
        .await?;
    Ok(Checked {
        files,
        digest,
        changes: changes?,
    })
}

async fn apply(
    source: &Live,
    batch: Arc<Publication>,
    files: native::Files,
    index: usize,
    item: native::PublishedFile,
    stop: &StopToken,
) -> Result<State> {
    if stop.is_cancelled() {
        return Ok(State::Failed);
    }
    let prepared = tokio::task::spawn_blocking(move || item.prepare(&files))
        .await
        .map_err(|_| invalid())?
        .map_err(adapter_error)?;
    let req = call(&source.store, "admitPublishedFile");
    let owner = source.owner.clone();
    let (prepared, permit) = source
        .store
        .write(move |db| {
            let grant = batch.admit(db, &req, &owner, index, prepared.action())?;
            Ok((prepared, grant))
        })
        .await?;
    let operation = id(&permit.operation)?.to_owned();
    let live = Live {
        operation: operation.clone(),
        ..source.clone()
    };
    let stopped = stop.clone();
    let result = tokio::task::spawn_blocking(move || {
        prepared.apply(
            permit.grant,
            || {
                if stopped.is_cancelled() {
                    return Err(io::ErrorKind::Interrupted.into());
                }
                live.publication_authority()
            },
            |change, before, after| live.changing(change, before, after),
        )
    })
    .await;
    let req = call(&source.store, "settlePublishedFile");
    let owner = source.owner.clone();
    source
        .store
        .write(move |db| {
            let (state, result) = match result {
                Ok(Ok(change)) if change.operation_id == operation => {
                    (State::Succeeded, effects::file_result(db, &operation)?)
                }
                Ok(Err(error))
                    if !matches!(
                        error,
                        native::Error::FileRecoveryRequired | native::Error::Unknown(_)
                    ) =>
                {
                    (State::Failed, json!({"error":reason(&error)}))
                }
                _ => (State::Unknown, json!({"reconcile":true})),
            };
            effects::settle(db, &req, Owner::Run(&owner), &operation, state, result)?;
            let status = if matches!(state, State::Succeeded) {
                "succeeded"
            } else {
                "failed"
            };
            execution::finish_attempt(db, &req, &owner, &permit.attempt_id, status, None, None)?;
            Ok(state)
        })
        .await
}

pub(super) async fn publish(
    source: &Live,
    checked: Checked,
    stop: &StopToken,
) -> Result<(State, Value)> {
    let req = call(&source.store, "beginCommandPublication");
    let owner = source.owner.clone();
    let operation = source.operation.clone();
    let attempt = source
        .store
        .write(move |db| {
            let ticket = command_snapshot::begin(
                db,
                &req,
                &owner,
                &operation,
                &checked.digest,
                &checked.changes,
            )?;
            Ok((Arc::new(ticket), checked.changes))
        })
        .await;
    let (batch, changes) = match attempt {
        Ok(result) => result,
        Err(error) if matches!(error.status, 400 | 403 | 404 | 409 | 422) => {
            return Ok((State::Failed, json!({"error":error.message})));
        }
        Err(error) => return Err(error),
    };
    let mut state = State::Succeeded;
    for (index, change) in changes.into_iter().enumerate() {
        state = match apply(
            source,
            batch.clone(),
            checked.files.clone(),
            index,
            change,
            stop,
        )
        .await
        {
            Ok(State::Succeeded) => continue,
            Ok(State::Failed) if index == 0 => State::Failed,
            _ => State::Unknown,
        };
        break;
    }
    let batch = Arc::into_inner(batch).ok_or_else(invalid)?;
    let req = call(&source.store, "settleCommandPublication");
    let owner = source.owner.clone();
    let mut result = source
        .store
        .write(move |db| batch.finish(db, &req, &owner, state))
        .await?;
    if matches!(state, State::Failed) {
        result["error"] = json!("The target changed before the first publication.");
    }
    Ok((state, result))
}
