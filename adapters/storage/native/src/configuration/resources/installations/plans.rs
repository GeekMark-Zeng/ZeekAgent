use super::*;
use time::{OffsetDateTime, format_description::well_known::Rfc3339};

#[derive(serde::Serialize, serde::Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Payload {
    pub id: String,
    pub kind: String,
    pub source: Value,
    pub workspace: Scope,
    pub destination: Scope,
    pub target: String,
    pub name: String,
    pub package: Package,
    pub components: Vec<Value>,
    pub archive_digest: String,
    pub archive_bytes: u64,
    pub limits: Limits,
    pub commit: Option<String>,
    pub environment: Option<String>,
}

impl Payload {
    pub fn owner(&self) -> Option<&str> {
        self.workspace.id.as_deref()
    }
    pub fn verify(&self, db: &Connection, profile: &Path) -> Result<()> {
        self.workspace.verify(db, profile, true)?;
        self.destination.verify(db, profile, true)?;
        super::super::super::unlocked(db, self.workspace.key())?;
        super::super::super::unlocked(db, self.destination.key())?;
        if self.kind == "plugin" {
            if self.destination.id.is_some()
                || self.target
                    != format!(
                        "plugins/{}/{}-{}",
                        self.owner().unwrap_or("user"),
                        self.name,
                        suffix(&self.id)?
                    )
                || db
                    .prepare_cached(
                        "SELECT 1 FROM zeek_plugins WHERE
                    owner=? AND name=? AND deleted=0",
                    )?
                    .exists(params![self.workspace.key(), self.name])?
            {
                return Err(conflict());
            }
        } else if self.kind != "skill"
            || self.destination != self.workspace
            || self.target != self.workspace.file(&format!("skills/{}", self.name))
            || self.package.name != self.name
        {
            return Err(conflict());
        }
        archive::normal(&self.target)
    }
}

fn suffix(id: &str) -> Result<&str> {
    id.get(id.len().saturating_sub(8)..)
        .filter(|s| s.len() == 8 && s.bytes().all(|b| b.is_ascii_hexdigit()))
        .ok_or_else(conflict)
}

fn clock(now: &str) -> Result<OffsetDateTime> {
    OffsetDateTime::parse(now, &Rfc3339).map_err(|_| conflict())
}

fn state(db: &Connection, id: &str) -> Result<(Value, Value)> {
    let (version,status,job,public,internal):(i64,String,Option<String>,String,String)=db.query_row(
        "SELECT version,status,job_id,snapshot_json,payload_json FROM zeek_installation_plans WHERE id=?",
        [id],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?,r.get(4)?))).optional()?.ok_or_else(Error::missing)?;
    let plan: Value = serde_json::from_str(&public)?;
    let payload: Value = serde_json::from_str(&internal)?;
    if plan["id"] != id
        || plan["version"] != version
        || plan["status"] != status
        || job.as_deref() != plan["job_id"].as_str()
        || payload["id"] != id
        || payload["kind"] != plan["kind"]
        || payload["components"] != plan["components"]
        || payload["source"] != plan["source_ref"]
        || payload["workspace"]["id"] != plan["write_scope"]["workspace_id"]
        || digest(&payload)? != plan["digest"]
    {
        return Err(conflict());
    }
    Ok((plan, payload))
}

pub(super) fn get(db: &Connection, req: &Call) -> Result<Reply> {
    let (mut plan, _) = state(db, parameter(req, "plan_id")?)?;
    if plan["status"] == "ready" && clock(field(&plan, "expires_at")?)? <= clock(&req.now)? {
        plan["status"] = json!("expired")
    }
    let v = plan["version"].as_i64().ok_or_else(conflict)?;
    Ok(Reply::json(200, plan).version(v))
}

fn notify(db: &Connection, req: &Call, plan: &Value) -> Result<()> {
    emit(
        db,
        req,
        "configuration.changed",
        json!({"resource_id":plan["id"],"resource_kind":"installation_plan",
        "version":plan["version"],"config_digest":plan["digest"]}),
        json!({}),
    )?;
    Ok(())
}

fn save(db: &Connection, req: &Call, mut plan: Value, status: &str) -> Result<()> {
    let version = plan["version"].as_i64().ok_or_else(conflict)?;
    plan["updated_at"] = json!(req.now);
    plan["version"] = json!(version.checked_add(1).ok_or_else(conflict)?);
    plan["status"] = json!(status);
    validation::check("InstallationPlan", &plan)?;
    if db.execute(
        "UPDATE zeek_installation_plans SET version=version+1,status=?,job_id=?,snapshot_json=?
        WHERE id=? AND version=?",
        params![
            status,
            plan["job_id"].as_str(),
            plan.to_string(),
            field(&plan, "id")?,
            version
        ],
    )? != 1
    {
        return Err(conflict());
    }
    notify(db, req, &plan)
}

fn bound(db: &Connection, job: &execution::JobLease) -> Result<(Value, Payload)> {
    let (plan, payload) = state(db, field(&job.payload, "plan_id")?)?;
    if job.kind != "installation"
        || plan["job_id"] != job.job_id
        || plan["digest"] != job.payload["approved_digest"]
    {
        return Err(conflict());
    }
    let payload: Payload = serde_json::from_value(payload)?;
    if !db
        .prepare_cached(
            "SELECT 1 FROM zeek_installation_plans WHERE id=? AND owner=? AND kind=? AND target=?",
        )?
        .exists(params![
            payload.id,
            payload.workspace.key(),
            payload.kind,
            payload.name
        ])?
    {
        return Err(conflict());
    }
    Ok((plan, payload))
}

pub(super) fn worker_copy(db: &Connection, job: &execution::JobLease) -> Result<(Value, Payload)> {
    execution::validate_job_lease(db, &worker::call(job), job)?;
    let (plan, payload) = bound(db, job)?;
    if plan["status"] != "executing" {
        return Err(conflict());
    }
    Ok((plan, payload))
}

/// A manually resumed failed job must reclaim its logical name. The name
/// indexed by SQLite is not an installation path or a random version suffix.
pub(super) fn reclaim(db: &Connection, job: &execution::JobLease) -> Result<()> {
    let req = worker::call(job);
    execution::validate_job_lease(db, &req, job)?;
    let (plan, payload) = bound(db, job)?;
    if plan["status"] == "executing" {
        return Ok(());
    }
    if plan["status"]!="failed" || db.prepare_cached("SELECT 1 FROM zeek_installation_plans
        WHERE owner=?1 AND kind=?2 AND target=?3 AND id<>?4 AND
          (status='executing' OR (job_id IS NOT NULL AND rowid>(SELECT rowid FROM zeek_installation_plans WHERE id=?4)))")?
        .exists(params![payload.workspace.key(),payload.kind,payload.name,payload.id])?{
        return Err(conflict())
    }
    save(db, &req, plan, "executing")
}

pub(super) fn finish(
    db: &Connection,
    req: &Call,
    job: &execution::JobLease,
    ok: bool,
) -> Result<()> {
    let (plan, _) = bound(db, job)?;
    if !ok && plan["status"] == "failed" {
        return Ok(());
    }
    if plan["status"] != "executing" {
        return Err(conflict());
    }
    save(db, req, plan, if ok { "completed" } else { "failed" })
}

/// Returns false once the directory move has durable intent. Such a job
/// must remain recoverable rather than releasing a possibly live name.
pub(crate) fn cancel_installation(
    db: &Connection,
    req: &Call,
    job: &str,
    payload: &Value,
) -> Result<bool> {
    let id = field(payload, "plan_id")?;
    let (plan, _) = state(db, id)?;
    if plan["job_id"] != job || plan["digest"] != payload["approved_digest"] {
        return Err(conflict());
    }
    if db
        .prepare_cached("SELECT 1 FROM zeek_installation_publications WHERE id=?")?
        .exists([id])?
    {
        return Ok(false);
    }
    match plan["status"].as_str() {
        Some("executing") => save(db, req, plan, "failed")?,
        Some("failed") => (),
        _ => return Err(conflict()),
    }
    Ok(true)
}

pub(super) fn execute(db: &Connection, req: &Call, profile: &Path) -> Result<Reply> {
    validation::check("InstallationExecute", &req.body)?;
    let id = parameter(req, "plan_id")?;
    let (mut plan, raw) = state(db, id)?;
    if req.body["expected_version"].as_i64() != req.version {
        return Err(invalid("The two version preconditions differ."));
    }
    if plan["digest"] != req.body["plan_digest"] {
        return Err(conflict());
    }
    if req.version != plan["version"].as_i64() {
        return Err(stale());
    }
    if let Some(job) = plan["job_id"].as_str() {
        let path = format!("/api/v1/jobs/{job}");
        return Ok(Reply::json(
            202,
            json!({"job_id":job,"status":"queued","links":{"job":path}}),
        )
        .location(path));
    }
    if plan["status"] != "ready" || clock(&req.now)? >= clock(field(&plan, "expires_at")?)? {
        return Err(Error::new(
            410,
            "preview_expired",
            "The installation plan has expired.",
        ));
    }
    let payload: Payload = serde_json::from_value(raw)?;
    payload.verify(db, profile)?;
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_installation_plans WHERE status='executing'
        AND owner=? AND kind=? AND target=?",
        )?
        .exists(params![payload.workspace.key(), payload.kind, payload.name])?
    {
        return Err(conflict());
    }
    let accepted = execution::enqueue_job(
        db,
        req,
        "installation",
        json!({"plan_id":id,"approved_digest":plan["digest"]}),
        "restart",
        None,
    )?;
    plan["job_id"] = accepted["job_id"].clone();
    save(db, req, plan, "executing")?;
    let location = field(&accepted["links"], "job")?.to_string();
    Ok(Reply::json(202, accepted).location(location))
}

fn present(scope: &Scope, path: &str) -> Result<bool> {
    let Some((path, _pins)) = scope.parent(path, false)? else {
        return Ok(false);
    };
    match std::fs::symlink_metadata(path) {
        Ok(_) => Ok(true),
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(false),
        Err(_) => Err(forbidden()),
    }
}

fn components(
    p: &Package,
    scope: &Scope,
    root: &Path,
    files: &Archive,
    kind: &str,
    name: &str,
) -> Result<Vec<Value>> {
    let owner = scope.id.as_deref();
    p.components.iter().map(|entry|{
        let digest=if entry.kind=="skill"{files::hash(files.files.get(&entry.path).map(Vec::as_slice))}
            else{digest(&entry.definition)?};
        let qualified=if kind=="plugin"{format!("plugin:{}:{name}/{}",owner.unwrap_or("user"),entry.name)}
            else if let Some(workspace)=owner{format!("workspace:{workspace}:{name}")}
            else{format!("user:{name}")};
        Ok(json!({"scope":if kind=="plugin"{"plugin"}else{managed(owner)},"scope_id":owner,
            "qualified_name":qualified,"writable":kind=="skill","path":public_path(&root.join(&entry.path))?,
            "digest":digest,"component_id":new_id(&entry.kind)}))
    }).collect()
}

pub(super) async fn create(store: &Store, req: Call, key: RequestKey) -> Result<Reply> {
    validation::check("ImportPlanCreate", &req.body)?;
    let kind = if req.operation == "planSkillImport" {
        "skill"
    } else {
        "plugin"
    };
    let id = new_id("install");
    let write = &req.body["write_scope"];
    let owner = match write["scope"].as_str() {
        Some("user") if write["workspace_id"].is_null() => None,
        Some("workspace") => Some(field(write, "workspace_id")?.to_owned()),
        _ => return Err(forbidden()),
    };
    let profile = store.directory().to_owned();
    let (limits, mut workspace, mut local) = store
        .read(move |db| {
            let workspace = Scope::load(db, &profile, owner.as_deref(), true)?;
            Ok((
                Limits::get(db)?,
                workspace,
                Scope::load(db, &profile, None, true)?,
            ))
        })
        .await?;
    let source = req.body["source_ref"].clone();
    let (mut archive, commit) = source::capture(store, &source, &limits, false).await?;
    let (mut archive, mut package) = tokio::task::spawn_blocking(move || {
        archive.unwrap_directory(kind)?;
        let package = archive.parse(kind)?;
        Ok::<_, Error>((archive, package))
    })
    .await
    .map_err(|_| Error::unavailable())??;
    let existing = if kind == "plugin" {
        let name = package.name.clone();
        let scope = workspace.key().to_owned();
        store
            .read(move |db| {
                Ok(db
                    .prepare_cached(
                        "SELECT 1 FROM zeek_plugins WHERE owner=? AND name=? AND deleted=0",
                    )?
                    .exists(params![scope, name])?)
            })
            .await?
    } else {
        false
    };
    let policy = req.body["conflict_policy"] == "rename";
    let (payload, renamed, hold) = tokio::task::spawn_blocking(move || {
        local.pin_identity()?;
        if workspace.id.is_none() {
            workspace.pin_identity()?;
        }
        let destination = if kind == "plugin" {
            local.clone()
        } else {
            workspace.clone()
        };
        let mut name = package.name.clone();
        let mut renamed = false;
        if existing
            || kind == "skill" && present(&workspace, &workspace.file(&format!("skills/{name}")))?
        {
            if !policy {
                return Err(conflict());
            }
            name = format!(
                "{}-{}",
                package
                    .name
                    .chars()
                    .take(48)
                    .collect::<String>()
                    .trim_end_matches('-'),
                suffix(&id)?
            );
            renamed = true;
            if kind == "skill" {
                package.components[0].definition["name"] = json!(name);
                archive.files.insert(
                    "SKILL.md".into(),
                    skills::encode(&package.components[0].definition)?,
                );
                package = archive.parse(kind)?;
            }
        }
        let target = if kind == "plugin" {
            format!(
                "plugins/{}/{}-{}",
                workspace.id.as_deref().unwrap_or("user"),
                name,
                suffix(&id)?
            )
        } else {
            workspace.file(&format!("skills/{name}"))
        };
        if present(&destination, &target)? {
            return Err(conflict());
        }
        let environment = package.python().then(|| new_id("environment"));
        let components = components(
            &package,
            &workspace,
            &destination.root.join(&target),
            &archive,
            kind,
            &name,
        )?;
        let raw = archive.encode(&limits)?;
        let archive_bytes = raw.len() as u64;
        let archive_digest = files::hash(Some(&raw));
        let hold = artifacts::blob_guard::Hold::publish(&local.root, &archive_digest)?;
        artifacts::store_blob(&local.root, &archive_digest, &raw, limits.max_archive_bytes)?;
        let payload = Payload {
            id,
            kind: kind.into(),
            source,
            workspace,
            destination,
            target,
            name,
            package,
            limits,
            archive_bytes,
            archive_digest,
            components,
            commit,
            environment,
        };
        Ok::<_, Error>((payload, renamed, hold))
    })
    .await
    .map_err(|_| Error::unavailable())??;
    let profile = store.directory().to_owned();
    let reply=store.mutate(req,key,|_,_|Ok(()),move|db,req|{
        payload.verify(db,&profile)?;
        let id=&payload.id;
        let aid=format!("artifact_{id}");
        let artifact=json!({"id":aid,"created_at":req.now,"updated_at":req.now,"version":1,
            "digest":payload.archive_digest,"byte_length":payload.archive_bytes,"media_type":"application/zip",
            "filename":format!("{}.zip",payload.name),"content_url":format!("/api/v1/artifacts/{aid}/content"),
            "status":"ready","origin":{"kind":"installation_plan","plan_id":id}});
        db.execute("INSERT INTO zeek_artifacts(id,snapshot_json) VALUES(?,?)",params![aid,artifact.to_string()])?;
        db.execute("INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
            VALUES('artifact',?,'installation_plan',?,'Approved package bytes')",params![aid,id])?;
        let raw=json!(payload);
        let expiry=clock(&req.now)?.checked_add(time::Duration::seconds(
            payload.limits.plan_ttl_seconds.try_into().map_err(|_|too_large())?)).ok_or_else(too_large)?
            .format(&Rfc3339).map_err(|_|too_large())?;
        let diagnostics=if renamed{vec![diagnostic("installation_renamed","info",
            "The destination was renamed to preserve existing files.",json!({}))]}else{vec![]};
        let plan=json!({"id":id,"version":1,"kind":kind,"created_at":req.now,"updated_at":req.now,
            "source_ref":payload.source,"write_scope":req.body["write_scope"],"digest":digest(&raw)?,
            "components":payload.components,"dependencies":payload.package.dependencies(),
            "permissions":payload.package.permissions,"approval_ids":[],"diagnostics":diagnostics,"expires_at":expiry,
            "archive_artifact_id":aid,"status":"ready","job_id":null});
        validation::check("InstallationPlan",&plan)?;
        db.execute("INSERT INTO zeek_installation_plans(id,kind,owner,target,status,version,snapshot_json,payload_json)
            VALUES(?,?,?,?,'ready',1,?,?)",
            params![id,kind,payload.workspace.key(),payload.name,plan.to_string(),raw.to_string()])?;
        notify(db,req,&plan)?;
        Ok(Reply::json(201,plan).version(1).location(format!("/api/v1/installation-plans/{id}")))
    }).await;
    drop(hold);
    reply
}
