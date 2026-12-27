//! Publish only a staged, exact digest. A durable move record binds both paths
//! and the staged directory ID across a crash. Never adopt pre-existing files.
use super::*;
use execution::JobLease;
use plans::Payload;
use std::{
    fs::{self, File, OpenOptions},
    io::Write,
};
use tempfile::TempDir;

pub(super) fn call(job: &JobLease) -> Call {
    let mut req = Call::new("installationWorker");
    req.epoch = job.epoch.clone();
    req
}

struct Marker {
    stage: String,
    identity: Value,
    environment: Option<Value>,
}

impl Marker {
    fn binding(&self, p: &Payload) -> Result<Value> {
        Ok(json!([
            p.id,
            p.target,
            self.stage,
            self.identity,
            self.environment,
            digest(&json!(p))?
        ]))
    }
    fn load(db: &Connection, p: &Payload) -> Result<Option<Self>> {
        let Some((stage, raw, env, seal)) = db
            .query_row(
                "SELECT stage_path,identity,environment,digest FROM zeek_installation_publications
                WHERE id=? AND owner=? AND target=?",
                params![p.id, p.workspace.key(), p.target],
                |r| {
                    Ok((
                        r.get::<_, String>(0)?,
                        r.get::<_, String>(1)?,
                        r.get::<_, Option<String>>(2)?,
                        r.get::<_, String>(3)?,
                    ))
                },
            )
            .optional()?
        else {
            return Ok(None);
        };
        let marker = Self {
            stage,
            identity: serde_json::from_str(&raw)?,
            environment: env.map(|s| serde_json::from_str(&s)).transpose()?,
        };
        if marker.identity.is_null()
            || crate::unseal(db, "package-move", &seal)? != marker.binding(p)?
        {
            return Err(conflict());
        }
        Ok(Some(marker))
    }
    fn reserve(&self, db: &Connection, p: &Payload) -> Result<()> {
        let seal = crate::seal(db, "package-move", &self.binding(p)?)?;
        db.execute("INSERT INTO zeek_installation_publications(id,owner,target,stage_path,identity,digest,environment)
            VALUES(?,?,?,?,?,?,?)",params![p.id,p.workspace.key(),p.target,self.stage,self.identity.to_string(),
                seal,self.environment.as_ref().map(Value::to_string)])?;
        Ok(())
    }
}

fn destination(path: PathBuf, identity: Value) -> Scope {
    Scope {
        id: None,
        root: path,
        identity,
        location_epoch: 0,
    }
}

fn stage(
    profile: &Path,
    p: &Payload,
    limits: &Limits,
    cancel: &Cancellation,
) -> Result<(TempDir, Marker)> {
    let raw = artifacts::load_blob(
        profile,
        &p.archive_digest,
        p.archive_bytes,
        limits.max_archive_bytes,
    )?;
    let archive = Archive::decode(&raw, limits)?;
    if archive.digest()? != p.package.digest || archive.executable != p.package.executable_paths {
        return Err(conflict());
    }
    let _identity = p.workspace.pin_root()?;
    let (target, _pins) = p
        .destination
        .parent(&p.target, true)?
        .ok_or_else(conflict)?;
    if fs::symlink_metadata(&target).is_ok() {
        return Err(conflict());
    }
    let root = target.parent().ok_or_else(forbidden)?;
    let temporary = tempfile::Builder::new()
        .prefix(".install-")
        .tempdir_in(root)
        .map_err(|_| forbidden())?;
    let mut stage = destination(temporary.path().into(), Value::Null);
    stage.pin_identity()?;
    for (name, contents) in &archive.files {
        if cancel.cancelled() {
            return Err(conflict());
        }
        let (path, _holds) = stage.parent(name, true)?.ok_or_else(forbidden)?;
        let mut options = OpenOptions::new();
        options.create_new(true).write(true);
        #[cfg(unix)]
        {
            use std::os::unix::fs::OpenOptionsExt;
            options.mode(if archive.executable.contains(name) {
                0o755
            } else {
                0o644
            });
        }
        let mut file = options.open(path).map_err(|_| forbidden())?;
        file.write_all(contents)
            .and_then(|_| file.sync_all())
            .map_err(|_| Error::unavailable())?;
    }
    let parent = p.target.rsplit_once('/').ok_or_else(conflict)?.0;
    let last = stage
        .root
        .file_name()
        .and_then(|name| name.to_str())
        .ok_or_else(forbidden)?;
    let path = format!("{parent}/{last}");
    Ok((
        temporary,
        Marker {
            stage: path,
            identity: stage.identity,
            environment: None,
        },
    ))
}

fn complete_evidence(root: &Scope, p: &Payload, limits: &Limits) -> Result<Vec<File>> {
    let _root = root.pin_root()?;
    let mut current = Archive::capture(&root.root, limits, true)?;
    #[cfg(windows)]
    {
        current.executable = p.package.executable_paths.clone();
    }
    if current.digest()? != p.package.digest {
        return Err(conflict());
    }
    current.hold(root)
}

impl Archive {
    /// Keep one handle per ancestor and file until the catalog is committed.
    /// Only the bytes read *after* taking each deny-write handle are trusted.
    pub fn hold(&self, root: &Scope) -> Result<Vec<File>> {
        use std::io::Read;
        let mut held = root.pin_root()?;
        let mut children = BTreeMap::<&str, BTreeSet<&str>>::new();
        for path in self.files.keys() {
            archive::normal(path)?;
            let mut key = path.as_str();
            while let Some((folder, leaf)) = key.rsplit_once('/') {
                children.entry(folder).or_default().insert(leaf);
                key = folder;
            }
            children.entry("").or_default().insert(key);
        }
        let mut block = vec![0; 64 * 1024];
        for (&folder, expected) in &children {
            let mut dir = root.root.clone();
            if !folder.is_empty() {
                dir.push(folder);
                let (_, mut pins) = root
                    .parent(&format!("{folder}/.review"), false)?
                    .ok_or_else(conflict)?;
                held.push(pins.pop().ok_or_else(conflict)?);
            }
            let mut names = expected.clone();
            for file in fs::read_dir(&dir).map_err(|_| conflict())? {
                let file = file.map_err(|_| conflict())?;
                let name = file.file_name().into_string().map_err(|_| conflict())?;
                if !names.remove(name.as_str()) {
                    return Err(conflict());
                }
                let full = if folder.is_empty() {
                    name
                } else {
                    format!("{folder}/{name}")
                };
                if children.contains_key(full.as_str()) {
                    continue;
                }
                let reviewed = self.files.get(&full).ok_or_else(conflict)?;
                let mut handle = files::open_regular(&file.path())?.ok_or_else(conflict)?;
                let meta = handle.metadata().map_err(|_| conflict())?;
                if meta.len() != reviewed.len() as u64 {
                    return Err(conflict());
                }
                #[cfg(unix)]
                {
                    use std::os::unix::fs::MetadataExt;
                    if (meta.mode() & 0o111 != 0) != self.executable.contains(&full) {
                        return Err(conflict());
                    }
                }
                for chunk in reviewed.chunks(block.len()) {
                    let bytes = &mut block[..chunk.len()];
                    handle.read_exact(bytes).map_err(|_| conflict())?;
                    if bytes != chunk {
                        return Err(conflict());
                    }
                }
                if handle.read(&mut block[..1]).map_err(|_| conflict())? != 0 {
                    return Err(conflict());
                }
                held.push(handle);
            }
            if !names.is_empty() {
                return Err(conflict());
            }
        }
        Ok(held)
    }
}

fn publish_directory(p: &Payload, marker: &Marker, limits: &Limits) -> Result<Vec<File>> {
    let mut pins = p.workspace.pin_root()?;
    let (target, holds) = p
        .destination
        .parent(&p.target, false)?
        .ok_or_else(conflict)?;
    let (from, source_holds) = p
        .destination
        .parent(&marker.stage, false)?
        .ok_or_else(conflict)?;
    if from.parent() != target.parent()
        || !from
            .file_name()
            .and_then(|x| x.to_str())
            .is_some_and(|v| v.starts_with(".install-"))
    {
        return Err(forbidden());
    }
    pins.extend(holds);
    pins.extend(source_holds);
    match (fs::symlink_metadata(&from), fs::symlink_metadata(&target)) {
        (Ok(_), Err(e)) if e.kind() == std::io::ErrorKind::NotFound => {
            let origin = destination(from.clone(), marker.identity.clone());
            drop(complete_evidence(&origin, p, limits)?);
            fs::rename(&from, &target).map_err(|_| conflict())?;
        }
        (Err(e), Ok(_)) if e.kind() == std::io::ErrorKind::NotFound => (),
        _ => return Err(conflict()),
    }
    let final_root = destination(target, marker.identity.clone());
    pins.extend(complete_evidence(&final_root, p, limits)?);
    Ok(pins)
}

fn install_skill(db: &Connection, req: &Call, p: &Payload) -> Result<String> {
    let [part] = p.package.components.as_slice() else {
        return Err(conflict());
    };
    let [meta] = p.components.as_slice() else {
        return Err(conflict());
    };
    let source = Source {
        scope: Some(&p.destination),
        layer: managed(p.owner()),
        path: Some(format!("{}/SKILL.md", p.target)),
        digest: field(meta, "digest")?.into(),
    };
    let mut row = skills::build(source, part.definition.clone(), part.assets.clone())?;
    let prior = catalog::load(db, "skill", p.owner())?;
    preserve_skill_identity(&mut row, &prior)?;
    if prior.get(row.id()).is_some_and(|it| !it.deleted) {
        return Err(conflict());
    }
    row.enabled = Some(true);
    row.prepare(prior.get(row.id()), &req.now)?;
    row.publish(db, req)?;
    Ok(row.id().into())
}

async fn install(store: &Store, lease: &Arc<JobLease>, cancel: &Cancellation) -> Result<Value> {
    if lease.attempt > 1 {
        let current = lease.clone();
        store.write(move |db| plans::reclaim(db, &current)).await?;
    }
    let task = lease.clone();
    let root = store.directory().to_owned();
    let (payload, marker, limits) = store
        .read(move |db| {
            let (_, payload) = plans::worker_copy(db, &task)?;
            payload.verify(db, &root)?;
            let marker = Marker::load(db, &payload)?;
            let mut limits = payload.limits.clone();
            limits.restrict(&Limits::get(db)?);
            Ok((Arc::new(payload), marker, limits))
        })
        .await?;
    if cancel.cancelled() {
        return Err(conflict());
    }
    let root = store.directory().to_owned();
    let marker = if let Some(previous) = marker {
        previous
    } else {
        let package = payload.clone();
        let active = cancel.clone();
        let allowed = limits.clone();
        let (temporary, mut marker) =
            tokio::task::spawn_blocking(move || stage(&root, &package, &allowed, &active))
                .await
                .map_err(|_| Error::unavailable())??;
        if payload.environment.is_some() {
            marker.environment =
                Some(source::prepare_environment(store, &payload, &limits, cancel).await?);
        }
        let key = lease.clone();
        let profile = store.directory().to_owned();
        store
            .write(move |db| {
                let (_, current) = plans::worker_copy(db, &key)?;
                current.verify(db, &profile)?;
                marker.reserve(db, &current)?;
                // A dropped worker future must never clean up a committed publication.
                let _staged = temporary.keep();
                Ok(())
            })
            .await?;
        let package = payload.clone();
        store
            .read(move |db| Marker::load(db, &package)?.ok_or_else(conflict))
            .await?
    };
    if cancel.cancelled() {
        return Err(conflict());
    }
    let package = payload.clone();
    let (pins, marker) = tokio::task::spawn_blocking(move || {
        let pins = publish_directory(&package, &marker, &limits)?;
        Ok::<_, Error>((pins, marker))
    })
    .await
    .map_err(|_| Error::unavailable())??;
    let job = lease.clone();
    let root = store.directory().to_owned();
    let result=store.write(move|db|{
        let req=call(&job);
        let (_,p)=plans::worker_copy(db,&job)?;
        p.verify(db,&root)?;
        let current=Marker::load(db,&p)?.ok_or_else(conflict)?;
        if marker.binding(&payload)?!=current.binding(&p)?{return Err(conflict())}
        db.execute("DELETE FROM zeek_installation_publications WHERE id=?",[&p.id])?;
        let id=if p.kind=="plugin"{plugins::install(db,&req,&p,&marker.identity,marker.environment.as_ref())?}
            else{install_skill(db,&req,&p)?};
        let result=json!({"kind":"installation","resource_kind":p.kind,"installed_resource_id":id,
            "environment_id":p.environment});
        validation::check("InstallationJobResult",&result)?;
        plans::finish(db,&req,&job,true)?;
        execution::complete_job(db,&req,&job,"succeeded",result,vec![])
    }).await;
    drop(pins);
    result
}

pub async fn installation_job(
    store: Arc<Store>,
    lease: JobLease,
    cancel: Cancellation,
) -> Result<Value> {
    if lease.kind != "installation" || store.epoch() != lease.epoch {
        return Err(conflict());
    }
    let job = Arc::new(lease);
    let failure = match install(&store, &job, &cancel).await {
        Ok(v) => return Ok(v),
        Err(error) => error,
    };
    store.write(move|db|{
        let req=call(&job);
        let pending=db.prepare_cached("SELECT 1 FROM zeek_installation_publications WHERE id=?")?
            .exists([field(&job.payload,"plan_id")?])?;
        let status=if pending{"recovery_required"}else if cancel.cancelled(){"cancelled"}else{"failed"};
        let diagnostic=diagnostic(&failure.code,"error","No components were activated. Verify the reviewed source and installation requirements.",json!({}));
        let settled=execution::complete_job(db,&req,&job,status,Value::Null,vec![diagnostic])?;
        if !pending{plans::finish(db,&req,&job,false)?;}
        Ok(settled)
    }).await
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn publishing_rejects_same_length_content_replaced_between_review_and_open() {
        let temp = tempfile::tempdir().unwrap();
        let mut scope = destination(temp.path().to_owned(), Value::Null);
        scope.pin_identity().unwrap();
        let mut image = Archive::default();
        image
            .files
            .insert("server.mjs".into(), b"approved payload".to_vec());
        fs::write(scope.root.join("server.mjs"), b"replaced payload").unwrap();
        assert!(image.hold(&scope).is_err());
    }
}
