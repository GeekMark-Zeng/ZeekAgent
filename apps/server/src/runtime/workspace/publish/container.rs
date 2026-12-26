//! The Linux process returns an untrusted archive. The service retains
//! the filesystem and operation seals locally until the confirmed exit.
use super::*;
use command_snapshot::container::Permit;

pub(in crate::runtime::workspace) struct Seal {
    permit: Permit,
    native: native::ContainerSeal,
}

pub(in crate::runtime::workspace) fn digest(
    files: &[(String, Vec<u8>)],
    directories: &[String],
) -> Result<String> {
    native::ContainerSeal::digest(files, directories).map_err(adapter_error)
}

fn authorization(live: &Live) -> impl FnMut() -> io::Result<Authority> + '_ {
    let mut events = live.store.subscribe();
    let mut prior: Option<Authority> = None;
    move || {
        if prior
            .as_ref()
            .is_none_or(|known| known.expires_at <= std::time::SystemTime::now())
            || events.has_changed().map_err(io::Error::other)?
        {
            events = live.store.subscribe();
            prior = Some(live.publication_authority()?);
        }
        prior
            .clone()
            .ok_or_else(|| io::Error::other("The container lost its authorization."))
    }
}

pub(in crate::runtime::workspace) async fn seal(
    live: &Live,
    before: &inputs::Capture,
) -> Result<Seal> {
    let req = call(&live.store, "bindContainerInputs");
    let owner = live.owner.clone();
    let op = live.operation.clone();
    let process = live.process.clone();
    let id = before.id.clone();
    let digest = before.files.digest().to_owned();
    let permit = live
        .store
        .read(move |db| {
            command_snapshot::container::seal(db, &req, &owner, &op, &process, &id, &digest)
        })
        .await?;
    let files = before.files.clone();
    let current = live.clone();
    tokio::task::spawn_blocking(move || {
        let target = Target::open(
            &current.store,
            permit.root().clone(),
            FileScope::default(),
            FileScope::default(),
            None,
        )?;
        let root = target.tree.files().map_err(adapter_error)?;
        let native = native::ContainerSeal::bind(
            root,
            files,
            permit.binding().clone(),
            permit.limit(),
            authorization(&current),
        )
        .map_err(adapter_error)?;
        Ok(Seal { permit, native })
    })
    .await
    .map_err(|_| invalid())?
}

async fn inspect(
    live: &Live,
    seal: Seal,
    files: Vec<(String, Vec<u8>)>,
    directories: Vec<String>,
    stop: StopToken,
) -> Result<writeback::Checked> {
    let Seal { permit, native } = seal;
    if live.operation != permit.binding().operation_id
        || live.process != permit.process()
        || live.owner.token != permit.binding().lease_token
        || stop.is_cancelled()
    {
        return Err(invalid());
    }
    let current = live.clone();
    let req = call(&live.store, "inspectContainerOutput");
    let (prepared, checked, snapshot, permit) = tokio::task::spawn_blocking(move || {
        let expected = digest(&files, &directories)?;
        let owner = current.owner.clone();
        let (permit, target, expected) =
            current.handle.block_on(current.store.read(move |db| {
                let target = permit.validate(db, &req, &owner, &expected)?;
                Ok((permit, target, expected))
            }))?;
        let snapshot = target.snapshot_id.clone();
        let mut auth = authorization(&current);
        let accepted = native
            .reconcile(files, directories, &expected, &stop, &mut auth)
            .map_err(adapter_error)?;
        let mut output = execution::prepare_copy(
            &current.store,
            target,
            serde_json::to_value(accepted.manifest())?,
            &expected,
        )?;
        accepted
            .visit(|path, bytes| {
                if stop.is_cancelled() || auth()?.binding != *permit.binding() {
                    return Err(io::ErrorKind::PermissionDenied.into());
                }
                output.file(path, bytes).map_err(io::Error::other)
            })
            .map_err(adapter_error)?;
        let (files, changes) = accepted.into_files();
        let checked = writeback::Checked {
            files,
            digest: expected,
            changes,
        };
        Ok::<_, Error>((output.finish()?, checked, snapshot, permit))
    })
    .await
    .map_err(|_| invalid())??;
    let owner = live.owner.clone();
    let req = call(&live.store, "retainContainerOutput");
    let digest = checked.digest.clone();
    live.store
        .write(move |db| {
            permit.validate(db, &req, &owner, &digest)?;
            let actual = execution::complete_capture(db, &req, Owner::Run(&owner), &prepared)?;
            if actual["snapshot_id"] != snapshot || actual["manifest"]["digest"] != digest {
                return Err(invalid());
            }
            command_snapshot::retain(db, &owner, &snapshot, Some(&permit.binding().operation_id))
        })
        .await?;
    Ok(checked)
}

/// The publication outcome is distinct from process success. A completed
/// nonzero exit can have confirmed file changes and still fails its task.
pub(in crate::runtime::workspace) async fn publish(
    live: &Live,
    seal: Seal,
    files: Vec<(String, Vec<u8>)>,
    directories: Vec<String>,
    stop: &StopToken,
) -> Result<(State, Value)> {
    let checked = match inspect(live, seal, files, directories, stop.clone()).await {
        Ok(value) => value,
        Err(e) => {
            return Ok((
                State::Failed,
                json!({"error":e.message,"published_paths":[]}),
            ));
        }
    };
    if stop.is_cancelled() {
        return Ok((
            State::Failed,
            json!({"error":"Publication was cancelled.","published_paths":[]}),
        ));
    }
    writeback::publish(live, checked, stop).await
}
