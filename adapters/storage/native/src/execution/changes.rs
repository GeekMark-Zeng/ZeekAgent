//! Review only immutable execution records. File I/O and comparisons run
//! outside the database transaction, with visibility checked again before
//! returning any result. A page never silently changes its source.
pub(super) mod delivery;

use std::{path::Path, sync::Arc};

use rusqlite::Connection;
use serde_json::{Value, json};

use super::{
    change_record, checkpoints,
    comparison::{self, MAX_BYTES},
    copies::path_key,
    field,
    runs::Run,
};
use crate::{
    Call, Error, Reply, Result, Store, artifacts, conversations::require_session, store::ReadView,
    visible_run,
};

pub const CHANGE_READS: &[&str] = &["getRunChanges", "getSessionFileChanges", "getRunChangeDiff"];

fn conflict() -> Error {
    Error::new(
        409,
        "version_conflict",
        "Task changes were updated. Refresh the change list.",
    )
}

fn invalid() -> Error {
    Error::new(
        422,
        "invalid_request",
        "Choose one valid recorded file source.",
    )
}

fn requested<'a>(req: &'a Call, key: &str) -> Option<&'a str> {
    req.query.get(key).map(String::as_str)
}

fn revision(req: &Call, record: &Value) -> Result<()> {
    if requested(req, "revision").is_some_and(|v| record["revision"] != v) {
        return Err(conflict());
    }
    Ok(())
}

fn latest(db: &Connection, id: &str) -> Result<Value> {
    require_session(db, id, false)?;
    let mut query = db.prepare_cached(
        "SELECT r.id FROM zeek_runs r WHERE r.session_id=?1
          AND EXISTS(SELECT 1 FROM zeek_operations o WHERE o.run_id=r.id
            AND o.status IN ('succeeded','failed','unknown')
            AND ((o.status='succeeded' AND (json_extract(o.snapshot_json,'$.normalized_action.tool')
                  IN ('write_file','edit_file','delete_file','apply_publication_file')
                  OR json_array_length(o.snapshot_json,'$.normalized_action.changes')>0))
              OR EXISTS(SELECT 1 FROM zeek_capture_links l
                  JOIN zeek_capture_changes f ON f.snapshot_id=l.snapshot_id
                  WHERE l.operation_id=o.id AND l.stage='after')))
         ORDER BY r.created_at DESC,r.rowid DESC",
    )?;
    for run in query.query_map([id], |r| r.get::<_, String>(0))? {
        let data = change_record::recorded_changes(db, &run?)?;
        if data["total"] != 0 {
            return Ok(data);
        }
    }
    Ok(Value::Null)
}

#[derive(Clone)]
struct Object {
    id: String,
    hash: String,
    size: u64,
}

#[derive(Clone)]
struct Pair(Option<Object>, Option<Object>);

impl Pair {
    fn size(&self) -> u64 {
        self.0
            .as_ref()
            .map_or(0, |v| v.size)
            .saturating_add(self.1.as_ref().map_or(0, |v| v.size))
    }

    fn load(&self, dir: &Path) -> Option<(Vec<u8>, Vec<u8>)> {
        let bytes = |src: &Option<Object>| match src {
            None => Some(vec![]),
            Some(v) => artifacts::load_blob(dir, &v.hash, v.size, v.size).ok(),
        };
        Some((bytes(&self.0)?, bytes(&self.1)?))
    }
}

fn authorized(db: &Connection, session: &str, run: &str, id: &str) -> Result<Object> {
    let meta = artifacts::get(db, id)?;
    if meta["status"] != "ready"
        || meta["origin"]["session_id"] != session
        || meta["origin"]["run_id"].as_str().is_some_and(|v| v != run)
        || meta["origin"]["snapshot_role"] == "manifest"
    {
        return Err(Error::missing());
    }
    Ok(Object {
        id: id.into(),
        hash: field(&meta, "digest")?.into(),
        size: meta["byte_length"]
            .as_u64()
            .ok_or_else(Error::unavailable)?,
    })
}

fn endpoints(
    db: &Connection,
    run: &str,
    session: &str,
    file: &Value,
) -> std::result::Result<Pair, &'static str> {
    const MISSING: &str = "snapshot_unavailable";
    if file["omitted_reason"] == "snapshot_unavailable" {
        return Err(MISSING);
    }
    if file["omitted_reason"] == "metadata_only" {
        return Err("metadata_only");
    }
    if file["continuous"] == false {
        return Err("intervening_changes");
    }
    let side = |name: &str, absent: &str| {
        if file["kind"] == absent {
            return Ok(None);
        }
        let id = file[format!("{name}_artifact_id")]
            .as_str()
            .ok_or(MISSING)?;
        let meta = authorized(db, session, run, id).map_err(|_| MISSING)?;
        if file[format!("{name}_hash")] != meta.hash {
            return Err(MISSING);
        }
        Ok(Some(meta))
    };
    let after = side("after", "delete")?;
    let before = if file["kind"] == "unchanged" {
        after.clone()
    } else {
        side("before", "add")?
    };
    Ok(Pair(before, after))
}

struct Access {
    run: String,
    session: String,
    objects: Vec<Object>,
}

type StatInput = std::result::Result<Pair, &'static str>;

impl Access {
    fn include(&mut self, pair: &Pair) {
        self.objects
            .extend([&pair.0, &pair.1].into_iter().flatten().cloned());
    }

    fn stats(&mut self, db: &Connection, file: &Value) -> StatInput {
        let pair = endpoints(db, &self.run, &self.session, file)?;
        if pair.size() > MAX_BYTES {
            return Err("size_limit");
        }
        self.include(&pair);
        Ok(pair)
    }

    fn check(self, db: &Connection) -> Result<()> {
        visible_run(db, &self.run)?;
        require_session(db, &self.session, false)?;
        for object in self.objects {
            let now = authorized(db, &self.session, &self.run, &object.id)?;
            if object.hash != now.hash || object.size != now.size {
                return Err(conflict());
            }
        }
        Ok(())
    }

    async fn verify(self, store: &ReadView) -> Result<()> {
        store.read(move |db| self.check(db)).await
    }
}

fn add_stats(file: &mut Value, input: StatInput, docs: &comparison::ChangeDocuments, root: &Path) {
    let result = input.and_then(|pair| {
        let before = pair.0.as_ref().map_or("", |v| v.hash.as_str());
        let after = pair.1.as_ref().map_or("", |v| v.hash.as_str());
        docs.stats(format!("{before}:{after}"), || pair.load(root))
    });
    let Some(fields) = file.as_object_mut() else {
        return;
    };
    match result {
        Ok((added, deleted)) => {
            fields.remove("line_stats_unavailable");
            fields.insert("added_lines".into(), json!(added));
            fields.insert("deleted_lines".into(), json!(deleted));
        }
        Err(reason) => {
            fields.remove("added_lines");
            fields.remove("deleted_lines");
            fields.insert("line_stats_unavailable".into(), json!(reason));
        }
    }
}

async fn overview(store: &ReadView, req: Arc<Call>) -> Result<Value> {
    let offset = comparison::offset(&req)?;
    let limit = requested(&req, "limit")
        .unwrap_or("200")
        .parse::<usize>()
        .ok()
        .filter(|n| (1..=200).contains(n))
        .ok_or_else(invalid)?;
    let plan = store
        .read({
            let req = Arc::clone(&req);
            move |db| {
                let mut data = if req.operation == "getRunChanges" {
                    change_record::recorded_changes(
                        db,
                        req.parameter("run_id").ok_or_else(Error::missing)?,
                    )?
                } else {
                    latest(db, req.parameter("session_id").ok_or_else(Error::missing)?)?
                };
                revision(&req, &data)?;
                if data.is_null() {
                    return Ok(None);
                }
                let mut access = Access {
                    run: field(&data, "run_id")?.into(),
                    session: field(&data, "session_id")?.into(),
                    objects: vec![],
                };
                let files = data["files"]
                    .as_array_mut()
                    .ok_or_else(Error::unavailable)?;
                let end = offset.saturating_add(limit).min(files.len());
                let next = (end < files.len()).then_some(end);
                files.truncate(end);
                files.drain(..offset.min(end));
                let inputs: Vec<_> = files.iter().map(|file| access.stats(db, file)).collect();
                data["next_offset"] = json!(next);
                Ok(Some((data, inputs, access)))
            }
        })
        .await?;
    let Some((mut data, inputs, access)) = plan else {
        return Ok(Value::Null);
    };
    let root = store.directory().to_path_buf();
    let body = comparison::project(store, req, move |docs, _| {
        let files = data["files"]
            .as_array_mut()
            .ok_or_else(Error::unavailable)?;
        for (file, pair) in files.iter_mut().zip(inputs) {
            add_stats(file, pair, docs, &root);
        }
        Ok(data)
    })
    .await?;
    access.verify(store).await?;
    Ok(body)
}

fn delivered(run: &Run, id: &str, path: &str) -> Option<Value> {
    let delivery = &run.snapshot["phases"]
        .as_array()?
        .iter()
        .rev()
        .find(|entry| {
            entry["phase"] == "response"
                && entry["status"] == "completed"
                && entry["details"]["delivery"]["final_message_id"] == id
        })?["details"]["delivery"];
    delivery["files"]
        .as_array()?
        .iter()
        .find(|item| item["path"] == path)
        .cloned()
}

fn locate(db: &Connection, req: &Call, run: &Run, path: &str) -> Result<Value> {
    if let Some(id) = requested(req, "delivery_message_id") {
        let mut file = delivered(run, id, path).ok_or_else(Error::missing)?;
        delivery::reconcile(db, &run.id, &mut file, &mut None)?;
        return Ok(file);
    }
    let files = if let Some(id) = requested(req, "checkpoint_id") {
        let saved = checkpoints::by_id(db, run, id)?;
        let key = saved["changes_revision"]
            .as_str()
            .ok_or_else(Error::missing)?;
        change_record::retained(db, run, key)?
    } else {
        let mut data = change_record::record(db, run)?;
        revision(req, &data)?;
        match data["files"].take() {
            Value::Array(v) => v,
            _ => return Err(Error::unavailable()),
        }
    };
    files
        .into_iter()
        .find(|v| v["path"] == path)
        .ok_or_else(Error::missing)
}

async fn diff(store: &ReadView, req: Arc<Call>) -> Result<Value> {
    let run_id = req.parameter("run_id").ok_or_else(Error::missing)?;
    let path = requested(&req, "path").ok_or_else(invalid)?;
    path_key(path).map_err(|_| invalid())?;
    let rev = requested(&req, "revision");
    let delivered = requested(&req, "delivery_message_id");
    let checkpoint = requested(&req, "checkpoint_id");
    if [rev, delivered, checkpoint].into_iter().flatten().count() > 1 {
        return Err(invalid());
    }
    let scope = json!(["task", run_id, path, rev, delivered, checkpoint]);
    if requested(&req, "document_id").is_some() {
        let id = run_id.to_owned();
        let saved = checkpoint.map(String::from);
        let owner = store
            .read(move |db| {
                let run = Run::load(db, &id)?;
                if let Some(key) = saved {
                    checkpoints::by_id(db, &run, &key)?;
                }
                Ok(run.session)
            })
            .await?;
        let result = comparison::project(store, Arc::clone(&req), move |docs, req| {
            docs.cached(&scope, req)?.ok_or_else(conflict)
        })
        .await?;
        let run = run_id.to_owned();
        let ids = ["before_artifact_id", "after_artifact_id"]
            .into_iter()
            .filter_map(|k| result[k].as_str().map(str::to_owned))
            .collect::<Vec<_>>();
        let result = store
            .read(move |db| {
                visible_run(db, &run)?;
                for id in ids {
                    authorized(db, &owner, &run, &id)?;
                }
                Ok(result)
            })
            .await?;
        return Ok(result);
    }
    if comparison::offset(&req)? != 0 {
        return Err(invalid());
    }
    let (pair, access) = store
        .read({
            let req = Arc::clone(&req);
            move |db| {
                let run = Run::load(db, req.parameter("run_id").ok_or_else(Error::missing)?)?;
                let file = locate(db, &req, &run, requested(&req, "path").ok_or_else(invalid)?)?;
                let pair = endpoints(db, &run.id, &run.session, &file);
                let mut access = Access {
                    run: run.id,
                    session: run.session,
                    objects: vec![],
                };
                if let Ok(files) = &pair {
                    access.include(files);
                }
                Ok((pair, access))
            }
        })
        .await?;
    let mut meta = comparison::meta(path);
    let root = store.directory().to_path_buf();
    let result = comparison::project(store, req, move |docs, req| {
        let src = match pair {
            Err(reason) => {
                meta["omitted_reason"] = json!(reason);
                return Ok(meta);
            }
            Ok(src) => src,
        };
        meta["before_artifact_id"] = json!(src.0.as_ref().map(|v| &v.id));
        meta["after_artifact_id"] = json!(src.1.as_ref().map(|v| &v.id));
        if !req.query.contains_key("view") && src.size() > MAX_BYTES {
            meta["omitted_reason"] = json!("size_limit");
            return Ok(meta);
        }
        let Some((old, new)) = src.load(&root) else {
            meta["omitted_reason"] = json!("snapshot_unavailable");
            return Ok(meta);
        };
        docs.render(scope, req, meta, old, new)
    })
    .await?;
    access.verify(store).await?;
    Ok(result)
}

pub async fn read_changes(store: &Store, req: Call) -> Result<Reply> {
    inspect_changes(&store.view, req).await
}

pub(crate) async fn inspect_changes(store: &ReadView, req: Call) -> Result<Reply> {
    if !req.epoch.is_empty() && req.epoch != store.epoch() {
        return Err(conflict());
    }
    let data = match req.operation.as_str() {
        "getRunChanges" | "getSessionFileChanges" => overview(store, Arc::new(req)).await?,
        "getRunChangeDiff" => diff(store, Arc::new(req)).await?,
        _ => return Err(Error::missing()),
    };
    Ok(Reply::json(200, data))
}
