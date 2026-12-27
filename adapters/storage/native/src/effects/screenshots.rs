//! Derive screenshot identities from a completed, owned browser journal.
//! Neither a user-provided image ID nor a filename authorizes a read.
mod retained;

use crate::{Call, Error, Reply, Result, Store, artifacts, visible_run};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::collections::BTreeSet;

fn stale() -> Error {
    Error::new(
        409,
        "version_conflict",
        "The recorded browser evidence is unavailable.",
    )
}

#[derive(PartialEq)]
struct Report {
    meta: Value,
    session: String,
    historical_operation: Option<String>,
}

fn owner(db: &Connection, req: &Call) -> Result<Report> {
    let get = |name: &str| {
        req.query
            .get(name)
            .map(String::as_str)
            .ok_or_else(Error::missing)
    };
    let process = req.parameter("process_id").ok_or_else(Error::missing)?;
    let session = get("session_id")?;
    let run = get("run_id")?;
    let id = get("report_id")?;
    let generation = get("generation")?
        .parse::<i64>()
        .ok()
        .filter(|v| *v > 0)
        .ok_or_else(|| Error::invalid("Specify the recorded generation."))?;
    visible_run(db, run)?;
    let operation:Option<String>=db.prepare_cached(
       "SELECT o.id FROM zeek_processes p JOIN zeek_operations o ON p.operation_id=o.id AND p.run_id=o.run_id
        JOIN zeek_runs r ON r.id=o.run_id JOIN zeek_browser_checkpoints c ON c.process_id=p.id AND c.state='finished'
       WHERE p.id=?1 AND p.status IN('exited','failed') AND r.session_id=?2 AND o.run_id=?3 AND o.generation=?4
         AND o.status IN('succeeded','failed') AND json_extract(o.snapshot_json,'$.normalized_action.tool')='run_browser'
         AND json_extract(o.snapshot_json,'$.result.process_id')=?1 AND json_extract(c.payload,'$.report_artifact_id')=?5
         AND json_extract(o.snapshot_json,'$.result.report_artifact_id')=?5")?
         .query_row(params![process,session,run,generation,id],|row|row.get(0)).optional()?;
    let Some(operation) = operation else {
        return retained::select(db, run, generation, Some(process))?
            .filter(|report| report.session == session && report.meta["id"] == id)
            .ok_or_else(Error::missing);
    };
    let meta = artifacts::get_for_session(db, id, session)?;
    let origin = &meta["origin"];
    if origin["kind"] != "browser"
        || origin["role"] != "report"
        || origin["operation_id"] != operation
        || origin["run_id"] != run
        || origin["process_id"] != process
        || origin["generation"] != generation
        || origin["session_id"] != session
        || !origin["execution_id"].is_string()
    {
        return Err(stale());
    }
    Ok(Report {
        meta,
        session: session.into(),
        historical_operation: None,
    })
}

pub(crate) fn captures(report: &Value) -> Result<Vec<(usize, Value)>> {
    let mut seen = BTreeSet::new();
    let mut entries = Vec::new();
    for (index, step) in report["steps"]
        .as_array()
        .ok_or_else(stale)?
        .iter()
        .enumerate()
    {
        if step["tool"] != "browser_take_screenshot" || step["status"] != "success" {
            continue;
        }
        let mut images = step["artifacts"]
            .as_array()
            .ok_or_else(stale)?
            .iter()
            .filter(|f| matches!(f["media_type"].as_str(), Some("image/jpeg" | "image/png")));
        let image = images.next().ok_or_else(stale)?;
        if images.next().is_some() || !seen.insert(image["artifact_id"].as_str().ok_or_else(stale)?)
        {
            return Err(stale());
        }
        entries.push((index, image.clone()));
    }
    Ok(entries)
}

pub async fn screenshots(store: &Store, req: Call) -> Result<Reply> {
    let (req, old) = store
        .read(move |db| {
            let item = owner(db, &req)?;
            Ok((req, item))
        })
        .await?;
    let (doc, bytes) =
        artifacts::download(store, old.meta["id"].as_str().ok_or_else(stale)?.to_owned()).await?;
    if doc != old.meta {
        return Err(stale());
    }
    let entries = tokio::task::spawn_blocking(move || {
        captures(&serde_json::from_slice(&bytes).map_err(|_| stale())?)
    })
    .await
    .map_err(|_| Error::unavailable())??;
    store
        .read(move |db| {
            if owner(db, &req)? != old {
                return Err(stale());
            }
            let mut items = vec![];
            for (index, image) in entries {
                let id = image["artifact_id"].as_str().ok_or_else(stale)?;
                let asset =
                    artifacts::get_for_session(db, id, &old.session).map_err(|_| stale())?;
                let hash = image["digest"].as_str().ok_or_else(stale)?;
                let matches = if let Some(operation) = &old.historical_operation {
                    asset["digest"] == hash
                        && retained::pinned(db, operation, &old.session, &asset, id)?
                } else {
                    [
                        "kind",
                        "process_id",
                        "operation_id",
                        "execution_id",
                        "run_id",
                        "session_id",
                        "generation",
                    ]
                    .iter()
                    .all(|key| old.meta["origin"][key] == asset["origin"][key])
                        && (asset["digest"] == hash || asset["digest"] == format!("sha256:{hash}"))
                };
                if !matches
                    || asset["media_type"] != image["media_type"]
                    || !asset["filename"].is_string()
                    || asset["status"] != "ready"
                {
                    return Err(stale());
                }
                items.push(
                    json!({"step":index,"artifact_id":id,"digest":asset["digest"],
                "filename":asset["filename"],"media_type":asset["media_type"]}),
                );
            }
            Ok(Reply::json(200, json!({"items":items})))
        })
        .await
}

pub(crate) fn latest(db: &Connection, run: &str, generation: i64) -> Result<Option<Value>> {
    let current = db.prepare_cached(
        "SELECT p.id,json_extract(c.payload,'$.report_artifact_id')
          FROM zeek_processes p JOIN zeek_operations o ON o.id=p.operation_id AND o.run_id=p.run_id
          JOIN zeek_browser_checkpoints c ON p.id=c.process_id AND c.state='finished'
         WHERE p.run_id=? AND o.generation=? AND o.status IN('succeeded','failed') AND p.status IN('exited','failed')
           AND json_extract(c.payload,'$.report_artifact_id')=json_extract(o.snapshot_json,'$.result.report_artifact_id')
         ORDER BY c.ordinal DESC LIMIT 1")?.query_row(params![run,generation],
        |r|Ok(json!({"run_id":run,"generation":generation,"process_id":r.get::<_,String>(0)?,
            "report_artifact_id":r.get::<_,String>(1)?}))).optional()?;
    if current.is_some() {
        return Ok(current);
    }
    Ok(retained::select(db,run,generation,None)?.map(|report| {
        json!({"run_id":run,"generation":generation,"process_id":report.meta["origin"]["process_id"],
            "report_artifact_id":report.meta["id"]})
    }))
}
