use super::*;

pub(super) async fn capture(
    store: &Store,
    source: &Value,
    limits: &Limits,
    transfer: bool,
) -> Result<(Archive, Option<String>)> {
    let limits = limits.clone();
    let source = source.clone();
    let profile = store.directory().to_owned();
    let reserved = store.workspace_reservations();
    let artifact = if source["kind"] == "artifact" {
        let id = field(&source, "artifact_id")?.to_string();
        let name = id.clone();
        store
            .read(move |db| {
                let file = artifacts::get(db, &name)?;
                if file["status"] != "ready"
                    || file["byte_length"]
                        .as_u64()
                        .is_none_or(|n| n > limits.max_archive_bytes)
                    || !(file["origin"]["kind"]
                        == if transfer {
                            "workspace_export"
                        } else {
                            "installation_plan"
                        }
                        || file["origin"]["kind"] == "upload"
                            && file["origin"]["purpose"] == "import"
                            && file["origin"]["session_id"].is_null())
                {
                    return Err(forbidden());
                }
                Ok(())
            })
            .await?;
        Some(artifacts::download(store, id).await?.1)
    } else {
        None
    };
    tokio::task::spawn_blocking(move || {
        match field(&source, "kind")? {
            "artifact" => Ok((
                Archive::decode(&artifact.ok_or_else(conflict)?, &limits)?,
                None,
            )),
            "local" => {
                let path = Path::new(field(&source, "path")?);
                // The profile can hold credentials, journals and protected
                // snapshots. It is never an implicitly exportable package.
                if !path.is_absolute()
                    || path
                        .components()
                        .any(|v| matches!(v, std::path::Component::ParentDir))
                {
                    return Err(forbidden());
                }
                crate::history::cutover::PrivatePaths::require_path(&reserved, path)?;
                let parent = Scope {
                    id: None,
                    root: path.parent().ok_or_else(forbidden)?.into(),
                    location_epoch: 0,
                    identity: Value::Null,
                };
                let _pins = parent.pin_root()?;
                let name = path
                    .file_name()
                    .and_then(|v| v.to_str())
                    .ok_or_else(forbidden)?;
                archive::normal(name)?;
                if !parent.directory(name)? {
                    files::open_regular(path)?.ok_or_else(Error::missing)?;
                }
                let real = path.canonicalize().map_err(|_| Error::missing())?;
                crate::history::cutover::PrivatePaths::require_path(&reserved, &real)?;
                Ok((Archive::local(path, &limits)?, None))
            }
            "git" => git(&profile, &source, &limits),
            _ => Err(invalid("Select an import source.")),
        }
    })
    .await
    .map_err(|_| Error::unavailable())?
}

fn git(profile: &Path, source: &Value, limits: &Limits) -> Result<(Archive, Option<String>)> {
    #[cfg(not(windows))]
    {
        let _ = (profile, source, limits);
        Err(dependency())
    }
    #[cfg(windows)]
    {
        let (bytes, commit) = zeekagent_sandbox::capture_git_package(
            profile,
            field(source, "url")?,
            source["ref"].as_str().unwrap_or("HEAD"),
            limits.source_timeout_seconds,
            limits.max_files,
            limits.max_archive_bytes,
        )
        .map_err(|e| match e {
            zeekagent_sandbox::Error::FileScope => forbidden(),
            zeekagent_sandbox::Error::FileLimit => too_large(),
            _ => dependency(),
        })?;
        Ok((Archive::decode(&bytes, limits)?, Some(commit)))
    }
}

pub(super) async fn prepare_environment(
    store: &Store,
    p: &plans::Payload,
    limits: &Limits,
    cancel: &Cancellation,
) -> Result<Value> {
    #[cfg(not(windows))]
    {
        let _ = (store, p, limits, cancel);
        Err(dependency())
    }
    #[cfg(windows)]
    {
        let sandbox = store.mcp.2.get().cloned().ok_or_else(dependency)?;
        let scope = p.destination.clone();
        let id = p.environment.clone().ok_or_else(conflict)?;
        let policy = &p.package.requirements;
        if !policy.packages.is_empty() && policy.index_url != "https://pypi.org/simple" {
            return Err(forbidden());
        }
        let lines = policy
            .packages
            .iter()
            .map(manifest::Requirement::line)
            .collect::<Vec<_>>();
        let unpinned = policy.unpinned_empty();
        let deadline = limits.install_timeout_seconds;
        let stop = cancel.clone();
        tokio::task::spawn_blocking(move || {
            let (path, _held) = scope
                .parent("environments/.index", true)?
                .ok_or_else(conflict)?;
            let root = path.parent().ok_or_else(conflict)?;
            let python = if unpinned {
                sandbox.prepare_empty_plugin_environment(root, &id, deadline, || stop.cancelled())
            } else {
                sandbox.prepare_plugin_environment(root, &id, &lines, deadline, || stop.cancelled())
            }
            .map_err(|_| dependency())?;
            let mut verified = Scope {
                id: None,
                root: root.join(&id),
                identity: Value::Null,
                location_epoch: 0,
            };
            verified.pin_identity()?;
            Ok(
                json!({"python":public_path(&python)?,"identity":verified.identity,
                "sandbox":sandbox.fingerprint().map_err(|_|dependency())?}),
            )
        })
        .await
        .map_err(|_| Error::unavailable())?
    }
}
