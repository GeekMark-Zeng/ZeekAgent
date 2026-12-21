//! Export and share use the same frozen, public conversation. Rendering
//! happens outside the writer. The worker publishes one job-owned artifact.
mod capture;
pub(super) mod render;
mod shares;
pub(super) use shares::{accept as share, execute as publish, preview};

use super::{conflict, current, nonempty, parameter, require_session};
use crate::{
    Call, Error, Reply, Result, Store, artifacts, emit,
    execution::{self, JobLease},
    new_id, settings,
};
use rusqlite::{Connection, params};
use serde_json::{Value, json};
use std::path::Path;
use zeekagent_models::client::Cancellation;

fn too_large() -> Error {
    Error::new(
        413,
        "payload_too_large",
        "The selected export exceeds its configured size limit.",
    )
}

fn limit(limits: &Value, key: &str) -> Result<u64> {
    limits[key]
        .as_u64()
        .filter(|n| *n > 0)
        .ok_or_else(Error::unavailable)
}

pub(super) fn prepare(db: &Connection, req: &Call) -> Result<Value> {
    let share = req.operation == "previewShare";
    let mut payload = capture::collect(
        db,
        req,
        if share {
            &req.body["options"]
        } else {
            &req.body
        },
    )?;
    if share {
        let files = render::share(db, &mut payload)?;
        payload["files"] = files;
    }
    Ok(payload)
}

fn verify(db: &Connection, req: &Call) -> Result<()> {
    let id = parameter(req, "session_id")?;
    if req.prepared["session_id"] != id
        || current(db, "session", id)? != req.prepared["document"]["session"]
        || req.prepared["limits"] != settings::read(db)?["exports"]
    {
        return Err(conflict(
            "The session or export settings changed during capture.",
        ));
    }
    for item in req.prepared["artifacts"]
        .as_array()
        .ok_or_else(Error::unavailable)?
    {
        if &artifacts::get_for_session(db, nonempty(item, "id")?, id)? != item {
            return Err(Error::unavailable());
        }
    }
    Ok(())
}

pub(super) fn accept(db: &Connection, req: &Call) -> Result<Reply> {
    verify(db, req)?;
    let mut payload = req.prepared.clone();
    payload["artifact_id"] = json!(new_id("artifact"));
    let ack = execution::enqueue_job(db, req, "export", payload, "restart", None)?;
    let job = nonempty(&ack, "job_id")?;
    db.execute("INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
        SELECT 'artifact',json_extract(value,'$.id'),'job',?1,'Frozen transcript attachment' FROM json_each(?2)",
        [job,&req.prepared["artifacts"].to_string()])?;
    let path = nonempty(&ack["links"], "job")?.to_owned();
    Ok(Reply::json(202, ack).location(path))
}

pub(crate) struct Generated {
    _hold: artifacts::blob_guard::Hold,
    content_type: &'static str,
    name: String,
    size: u64,
    digest: String,
}

impl Generated {
    pub(crate) fn prepare(
        root: &Path,
        bytes: &[u8],
        content_type: &'static str,
        name: &str,
        max: u64,
    ) -> Result<Self> {
        use sha2::{Digest, Sha256};
        let digest = format!("sha256:{}", hex::encode(Sha256::digest(bytes)));
        let hold = artifacts::blob_guard::Hold::publish(root, &digest)?;
        artifacts::store_blob(root, &digest, bytes, max)?;
        Ok(Self {
            _hold: hold,
            content_type,
            name: name.to_owned(),
            size: bytes.len() as u64,
            digest,
        })
    }

    pub(super) fn publish(self, db: &Connection, req: &Call, lease: &JobLease) -> Result<String> {
        execution::validate_job_lease(db, req, lease)?;
        let id = nonempty(&lease.payload, "artifact_id")?;
        self.attach(db, req, lease, id)
    }

    pub(crate) fn attach(
        self,
        db: &Connection,
        req: &Call,
        lease: &JobLease,
        id: &str,
    ) -> Result<String> {
        execution::validate_job_lease(db, req, lease)?;
        let record = json!({"id":id,"version":1,"created_at":req.now,"updated_at":req.now,"digest":self.digest,
           "media_type":self.content_type,"byte_length":self.size,"filename":self.name,"status":"ready",
           "content_url":format!("/api/v1/artifacts/{id}/content"),
           "origin":{"kind":"generated","session_id":lease.session_id,"job_id":lease.job_id}});
        db.execute(
            "INSERT INTO zeek_artifacts(id,snapshot_json) VALUES(?,?)",
            params![id, record.to_string()],
        )?;
        db.execute(
            "INSERT INTO zeek_retention_pins(target_kind,target_id,owner_kind,owner_id,reason)
           VALUES('artifact',?,'job',?,'Generated export')",
            [id, &lease.job_id],
        )?;
        emit(
            db,
            req,
            "artifact.created",
            json!({"artifact_id":id,"digest":self.digest,
            "media_type":self.content_type,"byte_length":self.size}),
            json!({"session_id":lease.session_id,"job_id":lease.job_id}),
        )?;
        Ok(id.to_owned())
    }
}

pub(super) async fn execute(store: &Store, lease: &JobLease, stop: &Cancellation) -> Result<()> {
    let directory = store.directory().to_owned();
    let maximum = store
        .read(|db| limit(&settings::read(db)?["exports"], "max_bytes"))
        .await?
        .min(limit(&lease.payload["limits"], "max_bytes")?);
    let request = lease.payload.clone();
    let output = tokio::task::spawn_blocking(move || {
        let file = render::bundle(&directory, &request, maximum)?;
        Generated::prepare(&directory, &file.bytes, file.media_type, file.name, maximum)
    })
    .await
    .map_err(|_| Error::unavailable())??;
    if stop.cancelled() {
        return Err(conflict("The export was interrupted."));
    }
    let lease = lease.clone();
    store
        .write(move |db| {
            let mut call = Call::new("completeExport");
            call.epoch = lease.epoch.clone();
            let session = lease.session_id.as_deref().ok_or_else(Error::missing)?;
            require_session(db, session, false)?;
            for item in lease.payload["artifacts"]
                .as_array()
                .ok_or_else(Error::unavailable)?
            {
                if &artifacts::get_for_session(db, nonempty(item, "id")?, session)? != item {
                    return Err(Error::unavailable());
                }
            }
            if output.size > limit(&settings::read(db)?["exports"], "max_bytes")? {
                return Err(too_large());
            }
            let id = output.publish(db, &call, &lease)?;
            execution::complete_job(
                db,
                &call,
                &lease,
                "succeeded",
                json!({"kind":"export","artifact_id":id,
            "format":lease.payload["options"]["format"]}),
                vec![],
            )?;
            Ok(())
        })
        .await
}
