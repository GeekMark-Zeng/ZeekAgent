//! Only the exact, explicitly reviewed public files may leave the profile.
//! A transport error after dispatch is an unknown effect, never a retry.
use super::{limit, too_large, verify};
use crate::conversations::{
    conflict, current, digest, expires, fresh, nonempty, parameter, require_session,
};
use crate::{
    Call, Error, Reply, Result, Store,
    effects::{self, Outcome, Owner, Plan},
    execution::{self, JobLease},
    providers, settings,
};
use rusqlite::{Connection, OptionalExtension, params};
use serde_json::{Value, json};
use std::{collections::BTreeMap, time::Duration};
use zeekagent_models::client::Cancellation;

const ENDPOINT: &str = "https://api.github.com/gists";

fn validate(data: &Value, limits: &Value) -> Result<()> {
    let files = data["files"].as_array().ok_or_else(Error::unavailable)?;
    let max = limit(limits, "gist_file_bytes")?;
    let mut size = data["description"]
        .as_str()
        .ok_or_else(Error::unavailable)?
        .len() as u64;
    if files.is_empty() || files.len() as u64 > limit(limits, "gist_max_files")? {
        return Err(too_large());
    }
    for item in files {
        let n = item["content"]
            .as_str()
            .ok_or_else(Error::unavailable)?
            .len() as u64;
        if n > max {
            return Err(too_large());
        }
        size = size.checked_add(n).ok_or_else(too_large)?;
    }
    if size > limit(limits, "gist_total_bytes")? {
        return Err(too_large());
    }
    Ok(())
}

fn content(preview: &Value) -> Result<String> {
    digest(
        &json!({"files":preview["files"],"visibility":preview["visibility"],"description":preview["description"]}),
    )
}

fn mismatch() -> Error {
    conflict("The publication must match the reviewed files and visibility.")
}

pub(in crate::conversations) fn preview(db: &Connection, req: &Call) -> Result<Reply> {
    verify(db, req)?;
    let id = crate::new_id("preview");
    let session = parameter(req, "session_id")?;
    let data = &req.prepared;
    let visibility = req.body["visibility"].as_str().unwrap_or("public");
    if !matches!(visibility, "public" | "secret") {
        return Err(mismatch());
    }
    let ttl = data["limits"]["preview_ttl_seconds"]
        .as_i64()
        .ok_or_else(Error::unavailable)?;
    let mut doc = json!({"id":id,"preview_id":id,"version":1,"created_at":req.now,"updated_at":req.now,
        "description":req.body["description"].as_str().unwrap_or(""),"files":data["files"],"visibility":visibility,
        "excluded_artifact_ids":data["excluded_artifact_ids"],"expires_at":expires(req,ttl)?});
    validate(&doc, &data["limits"])?;
    doc["content_digest"] = json!(content(&doc)?);
    let revision = execution::permission_revision(db, session)?;
    db.execute(
        "INSERT INTO zeek_share_previews(id,session_id,workspace_id,snapshot_json) VALUES(?,?,?,?)",
        params![id, session, data["workspace_id"].as_str(), doc.to_string()],
    )?;
    db.execute(
        "INSERT INTO zeek_share_scopes(preview_id,revision,epoch) VALUES(?,?,?)",
        params![id, revision, req.epoch],
    )?;
    Ok(Reply::json(201, doc).version(1))
}

pub(in crate::conversations) fn accept(db: &Connection, req: &Call) -> Result<Reply> {
    let session = parameter(req, "session_id")?;
    require_session(db, session, true)?;
    let id = nonempty(&req.body, "preview_id")?;
    let mut stmt=db.prepare_cached(
        "SELECT p.snapshot_json,p.workspace_id,p.job_id,p.publish_request_json,p.accepted_json,s.revision
          FROM zeek_share_previews p JOIN zeek_share_scopes s ON p.id=s.preview_id
          WHERE p.id=? AND p.session_id=? AND s.epoch=?"
    )?;
    let mut rows = stmt.query([id, session, &req.epoch])?;
    let row = rows.next()?.ok_or_else(Error::missing)?;
    let frozen: Value = serde_json::from_str(&row.get::<_, String>(0)?)?;
    let workspace: Option<String> = row.get(1)?;
    let revision: u64 = row.get(5)?;
    let mut body = req.body.clone();
    if body.get("visibility").is_none() {
        body["visibility"] = json!("public");
    }
    if frozen["content_digest"] != body["content_digest"]
        || frozen["content_digest"] != content(&frozen)?
        || frozen["visibility"] != body["visibility"]
        || frozen["id"] != id
    {
        return Err(mismatch());
    }
    if row.get::<_, Option<String>>(2)?.is_some() {
        if serde_json::from_str::<Value>(&row.get::<_, String>(3)?)? != body {
            return Err(mismatch());
        }
        return Ok(serde_json::from_str(&row.get::<_, String>(4)?)?);
    }
    fresh(req, &frozen)?;
    validate(&frozen, &settings::read(db)?["exports"])?;
    if execution::permission_revision(db, session)? != revision
        || current(db, "session", session)?["workspace_id"] != json!(workspace)
    {
        return Err(mismatch());
    }
    let credential = nonempty(&body, "credential_ref")?;
    let version = providers::github_credential(db, credential, workspace.as_deref())?;
    let payload = json!({"preview":frozen,"session_id":session,"workspace_id":workspace,
        "permission_revision":revision,"credential_ref":credential,"credential_revision":version});
    let accepted = execution::enqueue_job(db, req, "share", payload, "reconcile", None)?;
    let location = nonempty(&accepted["links"], "job")?.to_owned();
    let reply = Reply::json(202, accepted).location(location);
    if db.execute(
        "UPDATE zeek_share_previews SET job_id=?,publish_request_json=?,accepted_json=?
        WHERE id=? AND job_id IS NULL",
        params![
            nonempty(&reply.body, "job_id")?,
            body.to_string(),
            serde_json::to_string(&reply)?,
            id
        ],
    )? != 1
    {
        return Err(mismatch());
    }
    Ok(reply)
}

fn credential(body: &Value) -> Result<(&str, i64)> {
    Ok((
        nonempty(body, "credential_ref")?,
        body["credential_revision"].as_i64().ok_or_else(mismatch)?,
    ))
}

fn checked(db: &Connection, req: &Call, lease: &JobLease) -> Result<Value> {
    execution::validate_job_lease(db, req, lease)?;
    let data = &lease.payload;
    let session = nonempty(data, "session_id")?;
    let owner = lease.workspace_id.as_deref();
    require_session(db, session, true)?;
    let revision = execution::permission_revision(db, session)?;
    let public = &data["preview"];
    let (reference, version) = credential(data)?;
    let original:String=db.prepare_cached(
        "SELECT p.snapshot_json FROM zeek_share_previews p JOIN zeek_share_scopes s ON s.preview_id=p.id
           WHERE p.id=? AND p.job_id=? AND p.session_id=? AND p.workspace_id IS ? AND s.revision=? AND s.epoch=?"
    )?.query_row(params![nonempty(public,"id")?,lease.job_id,session,owner,revision,req.epoch],|r|r.get(0))
      .optional()?.ok_or_else(mismatch)?;
    if data["permission_revision"] != revision
        || serde_json::from_str::<Value>(&original)? != *public
        || public["content_digest"] != content(public)?
        || providers::github_credential(db, reference, owner)? != version
    {
        return Err(mismatch());
    }
    validate(public, &settings::read(db)?["exports"])?;
    effects::register(
        db,
        req,
        Owner::Job(lease),
        Plan {
            key: "create-gist",
            invocation: None,
            permission_epoch: revision,
            action: json!({"tool":"create_gist","preview_id":public["id"],"content_digest":public["content_digest"],
            "credential_revision":version,"visibility":public["visibility"]}),
            target: json!({"url":ENDPOINT,"purpose":"publish_reviewed_gist"}),
            context: json!({"mode":"trusted_local"}),
        },
    )
}

fn response(preview: &Value, body: &Value) -> Option<Value> {
    let id = body["id"].as_str()?;
    let address = body["html_url"].as_str()?;
    let url = url::Url::parse(address).ok()?;
    if id.is_empty()
        || !id.bytes().all(|c| c.is_ascii_alphanumeric())
        || url.scheme() != "https"
        || url.host_str() != Some("gist.github.com")
        || !address.starts_with("https://gist.github.com/")
        || url.query().is_some()
        || url.fragment().is_some()
        || url.path().trim_end_matches('/').rsplit('/').next()? != id
        || body["public"].as_bool()? != (preview["visibility"] == "public")
    {
        return None;
    }
    Some(json!({"kind":"share","gist_id":id,"gist_url":address,"visibility":preview["visibility"]}))
}

async fn send(request: reqwest::RequestBuilder, preview: &Value) -> Option<(Outcome, Value)> {
    let mut response_body = request.send().await.ok()?;
    let code = response_body.status().as_u16();
    if matches!(code, 400 | 401 | 403 | 404 | 413 | 422 | 429) {
        return Some((Outcome::Failed, Value::Null));
    }
    if code != 201
        || response_body
            .headers()
            .get("content-encoding")
            .is_some_and(|v| v != "identity")
    {
        return None;
    }
    let mut bytes = Vec::new();
    while let Some(chunk) = response_body.chunk().await.ok()? {
        if bytes.len().checked_add(chunk.len())? > 8 * 1024 * 1024 {
            return None;
        }
        bytes.extend_from_slice(&chunk);
    }
    let published = zeekagent_domain::strict_json(std::str::from_utf8(&bytes).ok()?).ok()?;
    Some((Outcome::Succeeded, response(preview, &published)?))
}

fn request(preview: &Value, token: &str) -> Result<reqwest::RequestBuilder> {
    let client = reqwest::Client::builder()
        .no_proxy()
        .https_only(true)
        .no_gzip()
        .user_agent("ZeekAgent")
        .redirect(reqwest::redirect::Policy::none())
        .retry(reqwest::retry::never())
        .timeout(Duration::from_secs(30))
        .build()
        .map_err(|_| Error::unavailable())?;
    let mut files = BTreeMap::new();
    for item in preview["files"].as_array().ok_or_else(mismatch)? {
        if files
            .insert(nonempty(item, "name")?, json!({"content":item["content"]}))
            .is_some()
        {
            return Err(mismatch());
        }
    }
    Ok(client.post(ENDPOINT).bearer_auth(token).header("Accept","application/vnd.github+json")
       .header("X-GitHub-Api-Version","2026-03-10").header("Accept-Encoding","identity")
       .json(&json!({"description":preview["description"],"public":preview["visibility"]=="public","files":files})))
}

pub(in crate::conversations) async fn execute(
    store: &Store,
    lease: &JobLease,
    stop: &Cancellation,
) -> Result<()> {
    let (id, version) = credential(&lease.payload)?;
    let token =
        providers::resolve_github_token(store, id, lease.workspace_id.as_deref(), version).await?;
    let preview = &lease.payload["preview"];
    let request = request(preview, &token)?;
    drop(token);
    if stop.cancelled() {
        return Err(conflict("The publication was interrupted."));
    }
    let owner = lease.clone();
    let operation = store
        .write(move |db| {
            let mut req = Call::new("startShare");
            req.epoch = owner.epoch.clone();
            let op = checked(db, &req, &owner)?;
            if op["status"] == "succeeded" {
                return Ok(op);
            }
            if op["status"] != "not_started" {
                return Err(Error::new(
                    409,
                    "operation_result_unknown",
                    "Reconcile the original publication before retrying.",
                ));
            }
            effects::start(db, &req, Owner::Job(&owner), &op)
        })
        .await?;
    let (outcome, result) = if operation["status"] == "succeeded" {
        let saved = &operation["result"];
        let source = json!({"id":saved["gist_id"],"html_url":saved["gist_url"],
            "public":saved["visibility"]=="public"});
        if response(preview, &source).as_ref() != Some(saved) {
            return Err(mismatch());
        }
        (Outcome::Succeeded, saved.clone())
    } else {
        tokio::select! {
           biased;
           _=stop.wait()=>None,
           receipt=send(request,preview)=>receipt,
        }
        .unwrap_or((Outcome::Unknown, Value::Null))
    };
    let owner = lease.clone();
    store
        .write(move |db| {
            let mut req = Call::new("finishShare");
            req.epoch = owner.epoch.clone();
            effects::settle(
                db,
                &req,
                Owner::Job(&owner),
                nonempty(&operation, "id")?,
                outcome,
                result.clone(),
            )?;
            let status = match outcome {
                Outcome::Unknown => "recovery_required",
                Outcome::Succeeded => "succeeded",
                Outcome::Failed => "failed",
            };
            execution::complete_job(db, &req, &owner, status, result, vec![])?;
            Ok(())
        })
        .await
}
