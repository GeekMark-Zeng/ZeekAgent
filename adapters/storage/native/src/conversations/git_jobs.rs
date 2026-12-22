//! Explicit Git requests use the same typed broker as an agent proposal,
//! but a user can approve a staged commit directly. Remote observation and
//! publication have separate durable operation keys. A resumed job consumes
//! a settled receipt before looking at a possibly already changed checkout.
use super::{current, transfer};
use crate::{
    Call, Error, Reply, RequestKey, Result, Store, artifacts, configuration,
    effects::{self, Owner},
    execution::{self, JobLease, copy_review},
    new_id,
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use sha2::{Digest, Sha256};
use std::{
    collections::BTreeSet,
    io,
    path::{Path, PathBuf},
    time::{Duration, SystemTime, UNIX_EPOCH},
};
use zeekagent_models::client::Cancellation;
use zeekagent_sandbox::{
    Error as NativeError, StopToken,
    git::{Prepared, Tree},
};
use zeekagent_security::{Authority, Binding, FileScope, HardLimit, PermissionLevel};

const MAX_INDEX: u64 = 32 * 1024 * 1024;
const READ: &str = "git-observe";
const WRITE: &str = "git-write";

fn mismatch() -> Error {
    Error::new(
        409,
        "dependency_conflict",
        "The approved Git state or workspace ownership changed.",
    )
}
fn rejected() -> Error {
    Error::new(
        403,
        "permission_denied",
        "The Git request is outside the active permissions.",
    )
}
fn stale() -> Error {
    Error::new(
        412,
        "version_conflict",
        "The Git branch, HEAD or index changed.",
    )
}
fn invalid() -> Error {
    Error::new(
        422,
        "invalid_request",
        "The Git action or receipt does not match the selected target.",
    )
}
fn map(e: NativeError) -> Error {
    match e {
        NativeError::FileRecoveryRequired => Error::outstanding(),
        NativeError::FileScope => rejected(),
        NativeError::FileLimit => Error::new(
            413,
            "capacity_exceeded",
            "The Git selection exceeds its limit.",
        ),
        NativeError::FileConflict => mismatch(),
        NativeError::Invalid(_) => invalid(),
        _ => Error::new(
            503,
            "dependency_unavailable",
            "The selected Git repository or command is unavailable.",
        ),
    }
}
fn text<'a>(v: &'a Value, key: &str) -> Result<&'a str> {
    v[key]
        .as_str()
        .filter(|s| !s.is_empty())
        .ok_or_else(invalid)
}
fn denied(path: &Path) -> Result<[PathBuf; 2]> {
    let exe = std::env::current_exe().map_err(|_| Error::unavailable())?;
    Ok([
        path.to_owned(),
        exe.parent().ok_or_else(Error::unavailable)?.into(),
    ])
}

fn bind(db: &Connection, base: &mut Value, request: &Value) -> Result<()> {
    let workspace = text(base, "workspace_id")?.to_owned();
    let branch = text(request, "branch")?;
    let target = text(request, "target")?;
    let head = text(request, "expected_head")?;
    let action = text(request, "action")?;
    let mut args = json!({"branch":branch,"expected_head":head});
    match action {
        "commit" if request["remote"].is_null() && request["force"] != true => {
            args["message"] = json!(text(request, "message")?)
        }
        "push" | "pull" if request["message"].is_null() => {
            args["remote"] = json!(text(request, "remote")?);
            args["force"] = json!(request["force"].as_bool().unwrap_or(false));
        }
        _ => return Err(invalid()),
    }
    base["permission_revision"] = base["location_epoch"].clone();
    if workspace != target {
        let (raw,revision,level,mode):(String,u64,String,String)=db.prepare_cached(
            "SELECT c.snapshot_json,s.permission_revision,s.permission_level,s.execution_mode
             FROM zeek_working_copies c JOIN zeek_sessions s ON c.session_id=s.id AND c.workspace_id=s.workspace_id
             WHERE c.id=? AND c.workspace_id=? AND c.id=s.working_copy_id AND s.deleted_at IS NULL AND s.archived_at IS NULL
               AND c.version=json_extract(c.snapshot_json,'$.version') AND c.status=json_extract(c.snapshot_json,'$.status')"
        )?.query_row([target,&workspace],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?,r.get(3)?)))
            .optional()?.ok_or_else(Error::missing)?;
        let copy: Value = serde_json::from_str(&raw)?;
        if copy["kind"] != "worktree"
            || copy["status"] != "ready"
            || copy["root_path"] != base["root"]
            || copy["workspace_id"] != workspace
            || copy["id"] != target
        {
            return Err(mismatch());
        }
        if mode != "trusted_local" || !matches!(level.as_str(), "workspace_full" | "full") {
            return Err(rejected());
        }
        base["permission_revision"] = json!(revision);
        base["permission_level"] = json!(level);
        for key in ["session_id", "base_snapshot_id"] {
            base[key] = json!(text(&copy, key)?)
        }
        base["working_copy_id"] = json!(target);
    }
    base["tool"] = json!(format!("git_{action}"));
    base["request"] = request.clone();
    base["args"] = args;
    Ok(())
}

fn validate(db: &Connection, payload: &Value) -> Result<()> {
    let workspace = text(payload, "workspace_id")?;
    let mut current_target = transfer::binding(db, workspace)?;
    current_target["configuration_version"] =
        current(db, "workspace", workspace)?["configuration_version"].clone();
    bind(db, &mut current_target, &payload["request"])?;
    if current_target
        .as_object()
        .ok_or_else(invalid)?
        .iter()
        .any(|(k, v)| payload[k] != *v)
    {
        return Err(mismatch());
    }
    Ok(())
}

fn tree<'a>(
    data: &'a Value,
    protected: &'a [PathBuf],
    reserved: &'a [PathBuf],
    scope: &'a FileScope,
) -> Result<Tree<'a>> {
    Ok(Tree {
        workspace: text(data, "workspace_id")?,
        root: Path::new(text(data, "root")?),
        identity: serde_json::from_value(data["root_identity"].clone())?,
        denied: protected,
        reserved,
        scope,
    })
}

pub(super) async fn accept(
    store: &Store,
    req: Call,
    key: RequestKey,
    mut data: Value,
) -> Result<Reply> {
    configuration::validate_api("GitOperationCreate", &req.body)?;
    let directory = store.directory().to_owned();
    let reserved = store.workspace_reservations();
    let (mut data, req, index) = store
        .read(move |db| {
            bind(db, &mut data, &req.body)?;
            let protected = denied(&directory)?;
            let scope = FileScope::default();
            let (target, raw) = tree(&data, &protected, &reserved, &scope)?
                .inspect(
                    text(&data, "tool")?,
                    &data["args"],
                    data["working_copy_id"].is_string(),
                )
                .map_err(|e| match e {
                    NativeError::FileConflict => stale(),
                    _ => map(e),
                })?;
            let hash = format!("sha256:{}", hex::encode(Sha256::digest(&raw)));
            if target["index_digest"] != hash {
                return Err(stale());
            }
            let hold = artifacts::blob_guard::Hold::publish(&directory, &hash)?;
            artifacts::store_blob(&directory, &hash, &raw, MAX_INDEX)?;
            data["target"] = target;
            data["index_bytes"] = json!(raw.len());
            data["index_artifact_id"] = json!(new_id("artifact"));
            Ok((data, req, hold))
        })
        .await?;
    data["timestamp"] = json!(
        SystemTime::now()
            .duration_since(UNIX_EPOCH)
            .map_err(|_| mismatch())?
            .as_secs()
    );
    store
        .write(move |db| {
            let _hold = index;
            if let Some(saved) = key.saved(db)? {
                return Ok(saved);
            }
            validate(db, &data)?;
            let accepted =
                execution::enqueue_job(db, &req, "git", data.clone(), "reconcile", None)?;
            let job = text(&accepted, "job_id")?;
            let id = text(&data, "index_artifact_id")?;
            let row = json!({"id":id,"created_at":req.now,"updated_at":req.now,"version":1,
            "digest":data["target"]["index_digest"],"byte_length":data["index_bytes"],
            "media_type":"application/octet-stream","filename":"git-index","status":"ready",
            "content_url":format!("/api/v1/artifacts/{id}/content"),
            "origin":{"kind":"git_input","workspace_id":data["workspace_id"],"job_id":job}});
            db.execute(
                "INSERT INTO zeek_artifacts(id,snapshot_json) VALUES(?,?)",
                params![id, row.to_string()],
            )?;
            db.execute(
                "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
           VALUES('artifact',?,'job',?,'Frozen Git index')",
                [id, job],
            )?;
            let location = text(&accepted["links"], "job")?.to_owned();
            let response = Reply::json(202, accepted).location(location);
            key.save(db, &response)?;
            Ok(response)
        })
        .await
}

fn verify(db: &Connection, req: &Call, lease: &JobLease) -> Result<()> {
    Owner::Job(lease).validate(db, req, false)?;
    let data = &lease.payload;
    validate(db, data)?;
    if lease.kind != "git"
        || lease.run_id.is_some()
        || lease.recovery_policy != "reconcile"
        || !db
            .prepare_cached(
                "SELECT 1 FROM zeek_workspace_job_owners WHERE workspace_id=? AND job_id=?",
            )?
            .exists(params![lease.workspace_id, lease.job_id])?
    {
        return Err(mismatch());
    }
    let stored = artifacts::get(db, text(data, "index_artifact_id")?)?;
    if stored["origin"]["kind"] != "git_input"
        || stored["origin"]["job_id"] != lease.job_id
        || stored["digest"] != data["target"]["index_digest"]
        || stored["byte_length"] != data["index_bytes"]
        || stored["status"] != "ready"
        || stored["origin"]["workspace_id"] != data["workspace_id"]
    {
        return Err(mismatch());
    }
    Ok(())
}

fn call(lease: &JobLease) -> Call {
    let mut req = Call::new("gitOperation");
    req.epoch = lease.epoch.clone();
    req
}

fn authority(db: &Connection, lease: &JobLease, operation: &str) -> Result<Authority> {
    let req = call(lease);
    verify(db, &req, lease)?;
    let data = &lease.payload;
    let workspace = text(data, "workspace_id")?;
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_operations WHERE id<>? AND status IN('unknown','running')
           AND json_extract(snapshot_json,'$.target.common_directory')=? COLLATE NOCASE",
        )?
        .exists([operation, text(&data["target"], "common_directory")?])?
    {
        return Err(mismatch());
    }
    let ceiling = if data["permission_level"].is_null() {
        PermissionLevel::Full
    } else {
        serde_json::from_value(data["permission_level"].clone())?
    };
    Ok(Authority {
        binding: Binding {
            workspace_id: workspace.to_owned(),
            session_id: lease
                .session_id
                .clone()
                .unwrap_or_else(|| format!("workspace:{workspace}")),
            run_id: Owner::Job(lease).key(),
            operation_id: operation.into(),
            database_generation: effects::database_generation(&req.epoch)?,
            run_generation: lease.attempt.try_into().map_err(|_| mismatch())?,
            permission_revision: data["permission_revision"].as_u64().ok_or_else(mismatch)?,
            lease_token: lease.token.clone(),
        },
        automatic: PermissionLevel::Full,
        limits: vec![HardLimit {
            source: "explicit_git_job".into(),
            permission: ceiling,
            allowed_tools: Some([text(data, "tool")?.to_owned()].into()),
        }],
        expires_at: SystemTime::now()
            .checked_add(Duration::from_secs(130))
            .ok_or_else(mismatch)?,
    })
}

async fn selection(
    store: &Store,
    lease: &JobLease,
    stop: &Cancellation,
) -> Result<(copy_review::Review, Vec<String>)> {
    let capture = copy_review::Capture {
        source: copy_review::Source::Job(Box::new(lease.clone())),
        id: new_id("snapshot"),
        epoch: lease.epoch.clone(),
    };
    let view = copy_review::read(store, capture, stop).await?;
    let current = view.manifest.clone();
    let root = store.directory().to_owned();
    let lease = lease.clone();
    let selected = store
        .read(move |db| {
            verify(db, &call(&lease), &lease)?;
            let base = execution::changesets::baseline(
                db,
                text(&lease.payload, "base_snapshot_id")?,
                text(&lease.payload, "workspace_id")?,
            )?;
            let length = base["byte_length"].as_u64().ok_or_else(mismatch)?;
            let bytes =
                artifacts::load_blob(&root, text(&base, "digest")?, length, 64 * 1024 * 1024)?;
            let saved: Value = serde_json::from_slice(&bytes)?;
            let mut names = BTreeSet::new();
            for manifest in [&saved, &current] {
                for input in manifest["files"].as_array().ok_or_else(mismatch)? {
                    names.insert(text(input, "path")?.to_owned());
                }
            }
            Ok(names.into_iter().collect())
        })
        .await?;
    Ok((view, selected))
}

fn selection_valid(lease: &JobLease, target: &Value) -> bool {
    lease.payload["target"].as_object().is_some_and(|base| {
        base.iter().all(|(key, value)| {
            (key == "phase" && value == "read_remote_head" && target["remote_head"].is_string())
                || *value == target[key]
        })
    })
}

fn prepare(
    directory: &Path,
    reserved: &[PathBuf],
    lease: &JobLease,
    paths: Option<&[String]>,
    remote_head: Option<&str>,
) -> Result<Prepared> {
    let data = &lease.payload;
    let protected = denied(directory)?;
    let scope = FileScope::default();
    let owner = tree(data, &protected, reserved, &scope)?;
    let tool = text(data, "tool")?;
    let args = &data["args"];
    let plan = if tool == "git_commit" {
        owner.commit(
            args,
            paths,
            Some(data["timestamp"].as_u64().ok_or_else(invalid)?),
            Some(true),
        )
    } else if let Some(head) = remote_head {
        owner.sync(tool, args, head, Some(true))
    } else {
        owner.prepare(tool, args, true)
    }
    .map_err(map)?;
    if !selection_valid(lease, &plan.target()) {
        return Err(stale());
    }
    Ok(plan)
}

pub(crate) fn validate_receipt(op: &Value, result: &Value) -> Result<()> {
    let request = &op["normalized_action"];
    let target = &op["target"];
    let expected = match request["tool"].as_str() {
        Some("git_commit") => text(target, "prepared_commit")?,
        Some("git_push") => text(target, "expected_head")?,
        Some("git_pull") => text(target, "remote_head")?,
        _ => return Err(invalid()),
    };
    let legal = |v: &Value| {
        v == &json!({"code":"git_index_preserved","severity":"warning",
        "message":"The commit succeeded. The original index was preserved."})
    };
    if target["phase"].is_string()
        || request["kind"] != "git"
        || op["job_id"].is_null()
        || result.as_object().is_none_or(|obj| obj.len() != 5)
        || result["operation_id"] != op["id"]
        || result["kind"] != "git"
        || result["head"] != expected
        || result["branch"] != target["branch"]
        || !matches!(expected.len(), 40 | 64)
        || !expected.bytes().all(|byte| byte.is_ascii_hexdigit())
        || result["diagnostics"].as_array().is_none_or(|v| {
            !(v.is_empty() || request["tool"] == "git_commit" && v.len() == 1 && legal(&v[0]))
        })
    {
        return Err(invalid());
    }
    Ok(())
}

fn receipt(db: &Connection, lease: &JobLease, key: &str) -> Result<Option<Value>> {
    let owner = Owner::Job(lease);
    let Some(op) = effects::registered(db, owner, key)? else {
        return Ok(None);
    };
    let action = &op["normalized_action"];
    if action["request"] != lease.payload["request"]
        || action["kind"] != "git"
        || action["tool"] != lease.payload["tool"]
        || op["job_id"] != lease.job_id
        || !selection_valid(lease, &op["target"])
        || op["action_digest"]
            != effects::digest(&json!({
                "action":action,"target":op["target"],"execution_context":op["execution_context"]
            }))?
    {
        return Err(mismatch());
    }
    match op["status"].as_str() {
        Some("not_started") => Ok(None),
        Some("succeeded") => {
            if key == WRITE {
                validate_receipt(&op, &op["result"])?;
            } else if op["target"]["phase"] != "read_remote_head"
                || !op["result"]["remote_head"].is_string()
            {
                return Err(mismatch());
            }
            Ok(Some(op["result"].clone()))
        }
        Some("running" | "unknown") => Err(Error::outstanding()),
        _ => Err(mismatch()),
    }
}

async fn dispatch(
    store: &Store,
    lease: &JobLease,
    stop: &Cancellation,
    key: &'static str,
    plan: Prepared,
    selection: Option<copy_review::Review>,
) -> Result<Option<Value>> {
    let grant = lease.clone();
    let target = plan.target();
    let proposal = plan.action().clone();
    let decision=store.write(move|db|{
        let req=call(&grant);
        verify(db,&req,&grant)?;
        if let Some(review)=selection{review.verify(db)?;}
        let owner=Owner::Job(&grant);
        let data=&grant.payload;
        let op=effects::register(db,&req,owner,effects::Plan{key,invocation:None,
            action:json!({"kind":"git","tool":data["tool"],"request":data["request"],
                "request_digest":hex::encode(proposal.fingerprint),"high_risk":proposal.high_risk}),
            target,context:json!({"mode":"trusted_local","working_copy_id":data["working_copy_id"]}),
            permission_epoch:data["permission_revision"].as_u64().ok_or_else(mismatch)?,
        })?;
        let id=text(&op,"id")?;
        let auth=authority(db,&grant,id)?;
        Ok(effects::job::git_grant(db,&req,&grant,&op,&auth,&proposal)?.map(|token|(id.to_owned(),token)))
    }).await?;
    let Some((id, grant)) = decision else {
        return Ok(None);
    };
    let worker = lease.clone();
    let view = store.view.clone();
    let operation = id.clone();
    let signal = StopToken::default();
    let stop_native = signal.clone();
    let mut task = tokio::task::spawn_blocking(move || {
        let runtime = tokio::runtime::Handle::current();
        plan.execute(grant,&stop_native,||{
            let owner=worker.clone();
            let id=operation.clone();
            runtime.block_on(view.read(move|db|{
                let now=authority(db,&owner,&id)?;
                if !db.prepare_cached("SELECT 1 FROM zeek_operations WHERE id=? AND job_id=? AND status='running'
                    AND claim_token=? AND (json_extract(snapshot_json,'$.normalized_action.high_risk')=0 OR EXISTS(
                      SELECT 1 FROM zeek_approvals a WHERE a.operation_id=zeek_operations.id AND a.job_id=zeek_operations.job_id
                      AND a.status='approved' AND a.request_version=zeek_operations.version-1
                      AND json_extract(a.snapshot_json,'$.action_digest')=json_extract(zeek_operations.snapshot_json,'$.action_digest')
                    ))")?.exists(params![id,owner.job_id,owner.token])?{
                    return Err(mismatch())
                }
                Ok(now)
            })).map_err(io::Error::other)
        })
    });
    let result = tokio::select! {
        biased;
        _=stop.wait()=>{signal.cancel();task.await}
        value=&mut task=>value
    };
    let settled = match result {
        Ok(Ok(result)) => Ok(result),
        Ok(Err(e)) => Err(map(e)),
        Err(_) => Err(Error::outstanding()),
    };
    let worker = lease.clone();
    store
        .write(move |db| {
            let req = call(&worker);
            let outcome = match &settled {
                Ok(value) => {
                    if key == WRITE {
                        validate_receipt(&effects::get(db, &id)?, value)?;
                    }
                    effects::Outcome::Succeeded
                }
                Err(err) if err.code == "operation_result_unknown" => effects::Outcome::Unknown,
                _ => effects::Outcome::Failed,
            };
            let value = settled.as_ref().ok().cloned().unwrap_or(Value::Null);
            effects::settle(db, &req, Owner::Job(&worker), &id, outcome, value)?;
            Ok(settled.map(Some))
        })
        .await
        .map_err(|_| Error::outstanding())?
}

pub(super) async fn execute(store: &Store, lease: &JobLease, stop: &Cancellation) -> Result<()> {
    let root = store.directory().to_owned();
    let worker = lease.clone();
    let (prior, observed) = store
        .read(move |db| {
            verify(db, &call(&worker), &worker)?;
            let size = worker.payload["index_bytes"]
                .as_u64()
                .ok_or_else(mismatch)?;
            artifacts::load_blob(
                &root,
                text(&worker.payload["target"], "index_digest")?,
                size,
                MAX_INDEX,
            )?;
            Ok((receipt(db, &worker, WRITE)?, receipt(db, &worker, READ)?))
        })
        .await?;
    let result = if let Some(receipt) = prior {
        receipt
    } else {
        let data = &lease.payload;
        let mut observation = observed;
        if data["tool"] != "git_commit" && observation.is_none() {
            let root = store.directory().to_owned();
            let reserved = store.workspace_reservations();
            let actor = lease.clone();
            let plan =
                tokio::task::spawn_blocking(move || prepare(&root, &reserved, &actor, None, None))
                    .await
                    .map_err(|_| mismatch())??;
            observation = dispatch(store, lease, stop, READ, plan, None).await?;
            if observation.is_none() {
                return Ok(());
            }
        }
        if stop.cancelled() {
            return Err(mismatch());
        }
        let (snapshot, paths) =
            if data["tool"] == "git_commit" && data["working_copy_id"].is_string() {
                let (review, names) = selection(store, lease, stop).await?;
                (Some(review), Some(names))
            } else {
                (None, None)
            };
        let actor = lease.clone();
        let root = store.directory().to_owned();
        let reserved = store.workspace_reservations();
        let plan = tokio::task::spawn_blocking(move || {
            let head = observation
                .as_ref()
                .map(|v| text(v, "remote_head"))
                .transpose()?;
            prepare(&root, &reserved, &actor, paths.as_deref(), head)
        })
        .await
        .map_err(|_| mismatch())??;
        let Some(result) = dispatch(store, lease, stop, WRITE, plan, snapshot).await? else {
            return Ok(());
        };
        result
    };
    let worker = lease.clone();
    store
        .write(move |db| {
            execution::complete_job(db, &call(&worker), &worker, "succeeded", result, vec![])?;
            Ok(())
        })
        .await
}
