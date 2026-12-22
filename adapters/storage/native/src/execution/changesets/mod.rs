//! A change set captures a fresh immutable proposal while holding the
//! workspace exclusively. Baseline replacement and public files commit once.
pub(crate) mod tree;

use super::{
    JobLease, complete_job, conflict, copies::review, enqueue_job, field, permission_revision,
    transaction,
};
use crate::{
    Call, Error, Reply, Result, Store,
    conversations::{self, digest, pages::Page},
    emit, new_id, settings,
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use zeekagent_models::client::Cancellation;

fn copy(db: &Connection, id: &str, write: bool) -> Result<Value> {
    let (session, raw): (String, String) = db
        .prepare_cached(
            "SELECT s.id,c.snapshot_json FROM zeek_working_copies c JOIN zeek_sessions s
             ON c.id=s.working_copy_id AND c.session_id=s.id AND c.workspace_id=s.workspace_id
           WHERE c.id=? AND json_extract(c.snapshot_json,'$.id')=c.id
              AND json_extract(c.snapshot_json,'$.version')=c.version",
        )?
        .query_row([id], |r| Ok((r.get(0)?, r.get(1)?)))
        .optional()?
        .ok_or_else(Error::missing)?;
    conversations::require_session(db, &session, write)?;
    Ok(serde_json::from_str(&raw)?)
}

pub(crate) fn metadata(db: &Connection, id: &str) -> Result<Value> {
    let (owner, raw): (String, String) = db
        .prepare_cached("SELECT session_id,snapshot_json FROM zeek_changesets WHERE id=?")?
        .query_row([id], |r| Ok((r.get(0)?, r.get(1)?)))
        .optional()?
        .ok_or_else(Error::missing)?;
    conversations::require_session(db, &owner, false)?;
    Ok(serde_json::from_str(&raw)?)
}

pub(super) fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    if let Some(id) = req.parameter("copy_id") {
        let current = copy(db, id, req.operation == "createChangeSet")?;
        return match req.operation.as_str() {
            "listChangeSets" => conversations::catalog::list(db, req),
            "createChangeSet" => create(db, req, current),
            _ => Err(Error::missing()),
        };
    }
    let id = req.parameter("changeset_id").ok_or_else(Error::missing)?;
    let changes = metadata(db, id)?;
    if req.operation == "getChangeSet" {
        let version = changes["version"].as_i64().ok_or_else(Error::unavailable)?;
        return Ok(Reply::json(200, changes).version(version));
    }
    let page = Page::start(db, req, json!([id, changes["digest"]]))?;
    let start = page.ordinal()?;
    let mut query = db.prepare_cached(
        "SELECT ordinal,snapshot_json FROM zeek_changeset_files WHERE changeset_id=? AND ordinal>=?
            ORDER BY ordinal LIMIT ?",
    )?;
    let mut rows = query.query(params![id, start, page.limit() + 1])?;
    let mut values = Vec::new();
    let mut next = None;
    while let Some(row) = rows.next()? {
        if values.len() == page.limit() {
            next = Some((row.get::<_, i64>(0)?.to_string(), String::new()));
            break;
        }
        values.push(serde_json::from_str(&row.get::<_, String>(1)?)?);
    }
    page.finish(db, values, next)
}

fn create(db: &Connection, req: &Call, item: Value) -> Result<Reply> {
    transaction(db, req)?;
    let expected = req
        .version
        .ok_or_else(|| Error::new(428, "version_required", "Supply the working-copy version."))?;
    if item["version"] != expected {
        return Err(Error::new(
            412,
            "version_conflict",
            "The working copy changed.",
        ));
    }
    if item["status"] != "ready"
        || !item["capture_job_id"].is_null()
        || (!req.body["base_snapshot_id"].is_null()
            && req.body["base_snapshot_id"] != item["base_snapshot_id"])
    {
        return Err(conflict(
            "Use the current ready working copy and its review baseline.",
        ));
    }
    let copy = field(&item, "id")?;
    let session = field(&item, "session_id")?;
    let refresh = req.body["refresh_target_base"] == true;
    let accepted = enqueue_job(
        db,
        req,
        "changeset",
        json!({
            "working_copy_id":copy,"base_snapshot_id":item["base_snapshot_id"],
            "session_id":session,"workspace_id":item["workspace_id"],"changeset_id":new_id("changeset"),
            "proposal_snapshot_id":new_id("snapshot"),"refresh_target_base":refresh,
            "refreshed_snapshot_id":refresh.then(||new_id("snapshot")),
            "permission_revision":permission_revision(db,session)?
        }),
        "restart",
        None,
    )?;
    let path = field(&accepted["links"], "job")?.to_owned();
    Ok(Reply::json(202, accepted).location(path))
}

pub(super) fn sync(db: &Connection, req: &Call, job: &Value, payload: &Value) -> Result<()> {
    if job["version"] == 1 {
        return Ok(());
    }
    let id = field(job, "id")?;
    let workspace = field(payload, "workspace_id")?;
    let copy = field(payload, "working_copy_id")?;
    let session = field(payload, "session_id")?;
    let held = match field(job, "status")? {
        "running" => {
            db.execute(
                "INSERT INTO zeek_workspace_job_owners(workspace_id,job_id) VALUES(?,?)",
                [workspace, id],
            )?;
            Some(id)
        }
        "waiting_approval" if job["kind"] != "git" => return Ok(()),
        "cancelling" | "recovery_required" => return Ok(()),
        _ => {
            if db.execute(
                "DELETE FROM zeek_workspace_job_owners WHERE workspace_id=? AND job_id=?",
                [workspace, id],
            )? == 0
            {
                return Ok(());
            }
            None
        }
    };
    if db.execute("UPDATE zeek_working_copies SET updated_at=?1,capture_job_id=?2,version=version+1,
        snapshot_json=json_set(snapshot_json,'$.version',version+1,'$.updated_at',?1,'$.capture_job_id',?2)
        WHERE id=?3 AND session_id=?4 AND workspace_id=?5 AND status='ready' AND capture_job_id IS ?6",
        params![req.now,held,copy,session,workspace,held.is_none().then_some(id)])?!=1{
        return Err(conflict("The working copy reservation changed."));
    }
    Ok(())
}

pub(crate) fn baseline(db: &Connection, id: &str, workspace: &str) -> Result<Value> {
    let raw: String = db
        .prepare_cached("SELECT snapshot_json FROM zeek_snapshots WHERE id=? AND workspace_id=?")?
        .query_row([id, workspace], |r| r.get(0))
        .optional()?
        .ok_or_else(Error::missing)?;
    let data: Value = serde_json::from_str(&raw)?;
    if !data["manifest"].is_object() {
        return Err(Error::unavailable());
    }
    let mut manifest = data["manifest"].clone();
    if db
        .prepare_cached(
            "SELECT 1 FROM zeek_history_snapshot_files WHERE manifest_digest=? AND
            (lower(path)='.zeek' OR lower(path) LIKE '.zeek/%' OR lower(path) LIKE '%/.zeek/%'
             OR lower(path) LIKE '%/.zeek') LIMIT 1",
        )?
        .exists([field(&manifest, "digest")?])?
    {
        manifest["frozen_profile_metadata"] = json!(true);
    }
    Ok(manifest)
}

pub(crate) async fn execute(store: &Store, lease: &JobLease, stop: &Cancellation) -> Result<()> {
    let capture = |id: &str| review::Capture {
        source: review::Source::Job(Box::new(lease.clone())),
        id: id.into(),
        epoch: lease.epoch.clone(),
    };
    let data = &lease.payload;
    let id = field(data, "changeset_id")?.to_owned();
    let original = field(data, "base_snapshot_id")?.to_owned();
    let workspace = field(data, "workspace_id")?.to_owned();
    let copy_id = field(data, "working_copy_id")?.to_owned();
    let proposal = field(data, "proposal_snapshot_id")?.to_owned();
    let fresh = if let Some(key) = data["refreshed_snapshot_id"].as_str() {
        Some(review::read(store, capture(key), stop).await?)
    } else {
        None
    };
    let current = review::read(store, capture(&proposal), stop).await?;
    let before = original.clone();
    let owner = workspace.clone();
    let (saved, options) = store
        .read(move |db| {
            Ok((
                baseline(db, &before, &owner)?,
                settings::read(db)?["working_copies"].clone(),
            ))
        })
        .await?;
    let reference = fresh
        .as_ref()
        .map(|r| r.reference().clone())
        .unwrap_or(saved);
    let work = lease.clone();
    let root = store.directory().to_owned();
    let key = id.clone();
    let signal = stop.clone();
    let (current, reference, mut files, diffs) = tokio::task::spawn_blocking(move || {
        let (files, diffs) = tree::changes(
            &root,
            &reference,
            &current.manifest,
            &options,
            Some(&key),
            &signal,
        )?;
        Ok::<_, Error>((current, reference, files, diffs))
    })
    .await
    .map_err(|_| Error::unavailable())??;
    if stop.cancelled() {
        return Err(conflict("The capture was interrupted."));
    }
    store.write(move|db|{
        let mut req=Call::new("publishChangeSet");
        req.epoch=work.epoch.clone();
        // Both captures advance the fork cursor. Publish in observation
        // order before changing the checked copy version.
        if let Some(other)=&fresh{
            other.publish(db,&req,"working_copy",&copy_id)?;
        }
        current.publish(db,&req,"changeset",&id)?;
        let base=if let Some(other)=fresh{
            let new=other.capture.id;
            if db.execute("UPDATE zeek_working_copies SET version=version+1,updated_at=?1,snapshot_json=json_set(
                  snapshot_json,'$.version',version+1,'$.updated_at',?1,
                  '$.initial_snapshot_id',coalesce(json_extract(snapshot_json,'$.initial_snapshot_id'),?2),
                  '$.base_snapshot_id',?3) WHERE id=?4 AND json_extract(snapshot_json,'$.base_snapshot_id')=?2
                  AND capture_job_id=?5",params![req.now,original,new,copy_id,work.job_id])?!=1{
                return Err(conflict("The review baseline changed."));
            }
            new
        }else{original};
        db.execute("INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
            VALUES('snapshot',?,'changeset',?,'Immutable baseline')",[&base,&id])?;
        for (artifact,diff) in diffs{diff.attach(db,&req,&work,&artifact)?;}
        tree::attach(db,&mut files,&base,&proposal)?;
        let hash=digest(&json!({"base":reference,"proposal":current.reference(),"files":files}))?;
        let summary=json!({"id":id,"version":1,"created_at":req.now,"updated_at":req.now,
            "working_copy_id":copy_id,"base_snapshot_id":base,"proposal_snapshot_id":proposal,
            "digest":hash,"status":"ready","file_count":files.len()});
        db.execute("INSERT INTO zeek_changesets(id,version,created_at,updated_at,working_copy_id,workspace_id,session_id,
            snapshot_json) VALUES(?1,1,?2,?2,?3,?4,?5,?6)",
            params![id,req.now,copy_id,workspace,work.session_id,summary.to_string()])?;
        let mut insert=db.prepare_cached("INSERT INTO zeek_changeset_files(changeset_id,file_id,ordinal,snapshot_json)
             VALUES(?,?,?,?)")?;
        for (index,file) in files.iter().enumerate(){
            insert.execute(params![id,field(file,"id")?,index,file.to_string()])?;
        }
        emit(db,&req,"changeset.changed",json!({"changeset_id":id,"working_copy_id":copy_id,"version":1,
            "digest":hash,"status":"ready","file_count":files.len()}),
            json!({"session_id":work.session_id,"job_id":work.job_id}))?;
        complete_job(db,&req,&work,"succeeded",json!({"kind":"changeset","changeset_id":id}),vec![])?;
        Ok(())
    }).await
}
