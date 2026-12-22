//! Large process streams have one immutable artifact, regardless of how many
//! subscribers replay it. Persist byte ranges, and hydrate only scoped reads.
use super::*;
use crate::{effects::processes, execution::Lease};
use std::io::{Seek, SeekFrom};

const FRAME: usize = 64 * 1024;
const RANGE: &str = "process-bytes/1";

struct Part {
    offset: usize,
    length: usize,
    hash: String,
}

pub struct PreparedStream {
    object: PreparedOutput,
    name: &'static str,
    parts: Vec<Part>,
}

/// Choose a boundary without splitting a valid multi-byte scalar or an
/// incomplete sequence the lossy UTF-8 decoder would replace as one unit.
fn span(data: &[u8]) -> usize {
    if data.len() <= FRAME {
        return data.len();
    }
    for at in (FRAME - 3)..FRAME {
        if (0xc2..=0xf4).contains(&data[at])
            && std::str::from_utf8(&data[at..FRAME]).is_err_and(|e| e.error_len().is_none())
        {
            return at;
        }
    }
    FRAME
}

impl PreparedStream {
    pub fn prepare(
        store: &Store,
        lease: &Lease,
        operation: &str,
        name: &'static str,
        bytes: &[u8],
        limit: u64,
    ) -> Result<Self> {
        if !matches!(name, "stdout" | "stderr") {
            return Err(Error::unavailable());
        }
        let object = prepare_output(
            store,
            Owner::Run(lease),
            operation,
            &format!("{name}.txt"),
            "application/octet-stream",
            bytes,
            limit,
        )?;
        let mut parts = Vec::new();
        let mut offset = 0;
        while offset < bytes.len() {
            let length = span(&bytes[offset..]);
            let hash = if length == bytes.len() {
                object.digest.clone()
            } else {
                digest(&bytes[offset..offset + length])
            };
            parts.push(Part {
                offset,
                length,
                hash,
            });
            offset += length;
        }
        Ok(Self {
            object,
            name,
            parts,
        })
    }

    pub fn id(&self) -> &str {
        self.object.id()
    }
    pub fn digest(&self) -> &str {
        self.object.digest()
    }

    pub fn attach(
        &self,
        db: &Connection,
        req: &Call,
        lease: &Lease,
        process: &str,
        complete: bool,
    ) -> Result<()> {
        attach(
            db,
            req,
            Owner::Run(lease),
            &self.object,
            json!({"process_id":process,"stream":self.name,"complete":complete}),
        )?;
        Ok(())
    }

    /// Publish exactly once in the final settlement transaction, including for
    /// commands that required a second capture after the broker exited.
    pub fn publish(self, db: &Connection, req: &Call, record: &Value) -> Result<()> {
        if self.parts.is_empty() {
            return Ok(());
        }
        let op = &self.object.operation_id;
        let item = &record["result"];
        let process = item["process_id"].as_str().ok_or_else(Error::unavailable)?;
        let artifact_key = format!("{}_artifact_id", self.name);
        if self.object.epoch != req.epoch
            || record["id"] != *op
            || !matches!(record["status"].as_str(), Some("succeeded" | "failed"))
            || record["normalized_action"]["tool"] != "run_command"
            || record["invocation_id"].as_str().is_none()
            || item[&artifact_key] != self.id()
            || item[format!("{}_digest", self.name)] != self.digest()
            || item["new_process_started"] != true
            || !db
                .prepare_cached(
                    "SELECT 1 FROM zeek_processes p JOIN zeek_launches l ON l.process_id=p.id
                JOIN zeek_operations o ON o.id=p.operation_id AND o.run_id=p.run_id
                WHERE p.id=? AND p.operation_id=? AND p.status IN ('exited','failed')
                 AND l.receipt_json IS NOT NULL AND o.status=? AND o.version=?
                 AND json_extract(p.snapshot_json,?)=?",
                )?
                .exists(params![
                    process,
                    op,
                    record["status"].as_str(),
                    record["version"].as_i64(),
                    format!("$.{artifact_key}"),
                    self.id()
                ])?
        {
            return Err(Error::unavailable());
        }
        let meta = get(db, self.id())?;
        if meta["origin"]["operation_id"] != *op
            || meta["origin"]["process_id"] != process
            || meta["origin"]["stream"] != self.name
            || meta["digest"] != self.digest()
            || meta["byte_length"] != self.object.size
        {
            return Err(Error::unavailable());
        }
        let scope = processes::event_scope(
            db,
            &json!({"run_id":record["run_id"],"generation":record["generation"],
            "invocation_id":record["invocation_id"],"operation_id":op}),
        )?;
        if !scope["attempt_id"].is_string() {
            return Err(Error::unavailable());
        }
        for part in self.parts {
            emit(
                db,
                req,
                "process.output",
                json!({"process_id":process,"stream":self.name,"text":"",
                "artifact_id":self.object.id,"output_offset":part.offset,"byte_length":part.length,
                "projection":RANGE,"range_digest":part.hash}),
                scope.clone(),
            )?;
        }
        Ok(())
    }
}

fn entitled(db: &Connection, event: &Value) -> Result<Option<Value>> {
    let p = &event["payload"];
    let name = match p["stream"].as_str() {
        Some(value @ ("stdout" | "stderr")) => value,
        _ => return Ok(None),
    };
    let material=db.prepare_cached(
        "SELECT a.snapshot_json,permit.grant_id FROM zeek_artifacts a
           JOIN zeek_processes p ON p.id=?2 AND p.status IN ('exited','failed')
           JOIN zeek_launches l ON l.process_id=p.id AND l.receipt_json IS NOT NULL
           JOIN zeek_operations o ON o.id=p.operation_id AND o.status IN ('succeeded','failed')
             AND o.run_id=p.run_id AND o.generation=?3
           JOIN zeek_runs r ON r.id=o.run_id AND r.id=?4 AND r.session_id=?5 AND r.turn_id=?6
           JOIN zeek_effect_permits permit ON permit.operation_id=o.id
             AND permit.invocation_id=?7 AND permit.attempt_id=?8
           JOIN zeek_sessions s ON s.id=r.session_id AND s.deleted_at IS NULL AND s.archived_at IS NULL
             AND s.permission_revision=permit.permission_revision
           JOIN zeek_workspaces w ON w.id=s.workspace_id AND w.archived_at IS NULL AND w.deleted_at IS NULL
          WHERE a.id=?1 AND json_extract(a.snapshot_json,'$.status')='ready'
            AND json_extract(a.snapshot_json,'$.origin.operation_id')=o.id
            AND json_extract(a.snapshot_json,'$.origin.session_id')=s.id
            AND json_extract(a.snapshot_json,'$.origin.run_id')=o.run_id
            AND json_extract(a.snapshot_json,'$.origin.generation')=o.generation
            AND json_extract(a.snapshot_json,'$.origin.process_id')=p.id
            AND json_extract(a.snapshot_json,'$.origin.stream')=?9
            AND json_extract(p.snapshot_json,'$.invocation_id')=permit.invocation_id
            AND json_extract(p.snapshot_json,'$.generation')=o.generation
            AND json_extract(p.snapshot_json,'$.'||?9||'_artifact_id')=a.id
            AND json_extract(o.snapshot_json,'$.invocation_id')=permit.invocation_id
            AND json_extract(o.snapshot_json,'$.result.process_id')=p.id
            AND json_extract(o.snapshot_json,'$.result.'||?9||'_artifact_id')=a.id
            AND json_extract(o.snapshot_json,'$.result.'||?9||'_digest')=json_extract(a.snapshot_json,'$.digest')
            AND (permit.approval_id IS NULL OR EXISTS (SELECT 1 FROM zeek_approvals x
              WHERE x.id=permit.approval_id AND x.operation_id=o.id AND x.status='approved'))")?
        .query_row(params![p["artifact_id"].as_str(),p["process_id"].as_str(),event["generation"].as_i64(),
           event["run_id"].as_str(),event["session_id"].as_str(),event["turn_id"].as_str(),
           event["invocation_id"].as_str(),event["attempt_id"].as_str(),name],
            |row|Ok((row.get::<_,String>(0)?,row.get::<_,Option<String>>(1)?))).optional()?;
    let Some((raw, grant)) = material else {
        return Ok(None);
    };
    if let Some(id) = grant
        && !effects::active_grant(db, &Call::new("processOutput"), &id)?
    {
        return Ok(None);
    }
    let artifact: Value = serde_json::from_str(&raw)?;
    if artifact["id"] != p["artifact_id"] {
        return Ok(None);
    }
    Ok(Some(artifact))
}

fn read(db: &Connection, meta: &Value, p: &Value) -> Result<String> {
    let hash = meta["digest"].as_str().ok_or_else(Error::unavailable)?;
    let size = meta["byte_length"]
        .as_u64()
        .ok_or_else(Error::unavailable)?;
    let offset = p["output_offset"].as_u64().ok_or_else(Error::unavailable)?;
    let length = p["byte_length"]
        .as_u64()
        .filter(|&n| {
            n > 0 && n <= FRAME as u64 && offset.checked_add(n).is_some_and(|end| end <= size)
        })
        .ok_or_else(Error::unavailable)?;
    let directory = db
        .path()
        .map(Path::new)
        .filter(|p| p.is_absolute())
        .and_then(Path::parent)
        .ok_or_else(Error::unavailable)?;
    let path = blob_path(directory, hash)?;
    if !plain(&path, false)? {
        return Err(Error::missing());
    }
    let mut file = File::open(path).map_err(|_| Error::missing())?;
    if file.metadata().map_err(|_| Error::missing())?.len() != size {
        return Err(Error::missing());
    }
    let mut bytes = vec![0; length as usize];
    file.seek(SeekFrom::Start(offset))
        .map_err(|_| Error::missing())?;
    file.read_exact(&mut bytes).map_err(|_| Error::missing())?;
    if p["range_digest"] != digest(&bytes) {
        return Err(Error::missing());
    }
    Ok(String::from_utf8_lossy(&bytes).into_owned())
}

pub(crate) fn project(db: &Connection, event: &mut Value, scoped: bool) -> Result<bool> {
    if event["payload"]["projection"] != RANGE {
        return Ok(true);
    }
    let Some(artifact) = entitled(db, event)? else {
        return Ok(false);
    };
    let payload = &mut event["payload"];
    if scoped && db.is_readonly("main")? {
        let Ok(text) = read(db, &artifact, payload) else {
            return Ok(false);
        };
        payload["text"] = json!(text);
    } else {
        payload["text"] = json!("");
        payload["text_omitted"] = json!(true);
    }
    let body = payload.as_object_mut().ok_or_else(Error::unavailable)?;
    body.remove("projection");
    body.remove("range_digest");
    Ok(true)
}
