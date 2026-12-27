//! Relate run snapshots, held questions and pending operations to the
//! exact checkpoint generation that owns them. No operations are started.
use super::{Error, Result, checkpoint, digest, field, layout::Layout, parse, wire::Archive};
use rusqlite::{Connection, Row, types::ValueRef};
use serde_json::{Value, json};
use std::path::Path;

pub fn scalar(value: ValueRef<'_>) -> Result<Value> {
    Ok(match value {
        ValueRef::Null => Value::Null,
        ValueRef::Integer(i) => Value::from(i),
        ValueRef::Real(n) => Value::Number(serde_json::Number::from_f64(n).ok_or(Error::Database)?),
        ValueRef::Text(s) => Value::String(
            std::str::from_utf8(s)
                .map_err(|_| Error::Database)?
                .to_owned(),
        ),
        ValueRef::Blob(_) => return Err(Error::Database),
    })
}

fn current(row: &Row<'_>, fields: &[&str]) -> Result<Value> {
    let snapshot = parse(&row.get::<_, String>("snapshot_json")?)?;
    if !snapshot.is_object() {
        return Err(Error::Identity);
    }
    for &name in ["id", "status"].iter().chain(fields) {
        if snapshot[name] != scalar(row.get_ref(name)?)? {
            return Err(Error::Identity);
        }
    }
    Ok(snapshot)
}

fn runs(db: &Connection, layout: &Layout, out: &mut Archive) -> Result<()> {
    let mut q = db.prepare(
        "SELECT r.*, t.session_id AS owner_session, t.graph_version AS owner_version,
            t.config_digest AS owner_digest, c.digest, c.snapshot_json AS configuration, s.active_run_id
       FROM zeek_runs r LEFT JOIN zeek_graph_threads t ON t.thread_id=r.thread_id
       LEFT JOIN zeek_config_snapshots c ON c.id=r.config_snapshot_id
       LEFT JOIN zeek_sessions s ON s.id=r.session_id ORDER BY r.id",
    )?;
    let mut rows = q.query([])?;
    while let Some(row) = rows.next()? {
        let snapshot = current(row, &["version", "generation", "session_id", "thread_id"])?;
        let config = row.get::<_, String>("digest")?;
        if row.get::<_, String>("owner_session")? != snapshot["session_id"]
            || row.get::<_, String>("owner_version")? != snapshot["graph_version"]
            || row.get::<_, String>("owner_digest")? != config
            || snapshot["config_digest"] != config
            || digest(&parse(&row.get::<_, String>("configuration")?)?)? != config
        {
            return Err(Error::Identity);
        }
        let slot = scalar(row.get_ref("slot_session_id")?)? == snapshot["session_id"]
            && scalar(row.get_ref("active_run_id")?)? == snapshot["id"]
            && row.get_ref("worker_owner")? == ValueRef::Null;
        let held = layout.protected.contains(field(&snapshot, "id")?);
        out.append(
            json!({"kind":"run","snapshot":snapshot,"requires_review":held,"owns_slot":slot}),
        )?;
    }
    Ok(())
}

fn facts(db: &Connection, out: &mut Archive) -> Result<()> {
    for (category, table, required) in [
        (
            "invocation",
            "zeek_invocations",
            &["run_id", "generation"][..],
        ),
        (
            "attempt",
            "zeek_attempts",
            &["run_id", "invocation_id", "kind"],
        ),
        ("operation", "zeek_operations", &["run_id"]),
        ("process", "zeek_processes", &["run_id", "operation_id"]),
        ("approval", "zeek_approvals", &["run_id", "operation_id"]),
        (
            "input",
            "zeek_run_inputs",
            &["run_id", "expected_generation"],
        ),
    ] {
        let mut q = db.prepare(&format!(
            "SELECT * FROM {table} WHERE run_id IS NOT NULL ORDER BY id"
        ))?;
        let mut rows = q.query([])?;
        while let Some(row) = rows.next()? {
            let mut snapshot = current(row, required)?;
            if category == "operation" {
                if row.get::<_, String>("owner_key")?
                    != format!("run:{}", field(&snapshot, "run_id")?)
                {
                    return Err(Error::Identity);
                }
                snapshot["logical_key"] = scalar(row.get_ref("logical_key")?)?;
            }
            out.append(json!({"kind":"fact","category":category,"snapshot":snapshot}))?;
        }
    }
    let mut q = db.prepare("SELECT * FROM zeek_run_questions ORDER BY id")?;
    let mut rows = q.query([])?;
    while let Some(row) = rows.next()? {
        let mut snapshot = json!({});
        for (i, key) in row.as_ref().column_names().into_iter().enumerate() {
            snapshot[key] = if key == "input_schema" {
                parse(&row.get::<_, String>(i)?)?
            } else {
                scalar(row.get_ref(i)?)?
            };
        }
        out.append(json!({"kind":"fact","category":"question","snapshot":snapshot}))?;
    }
    let mut q = db.prepare("SELECT * FROM zeek_run_continuations ORDER BY run_id")?;
    let mut rows = q.query([])?;
    while let Some(row) = rows.next()? {
        let id = row.get::<_, String>("run_id")?;
        let status = row.get::<_, String>("status")?;
        let payload = parse(&row.get::<_, String>("payload")?)?;
        out.append(json!({"kind":"fact","category":"continuation",
            "snapshot":{"id":id,"run_id":id,"status":status,"payload":payload}}))?;
    }
    Ok(())
}

fn key(row: &Row<'_>) -> Result<Value> {
    Ok(json!({"thread_id":row.get::<_,String>("thread_id")?,
        "checkpoint_ns":row.get::<_,String>("checkpoint_ns")?,
        "checkpoint_id":row.get::<_,String>("checkpoint_id")?}))
}

fn points(db: &Connection, layout: &Layout, out: &mut Archive) -> Result<()> {
    let mut q =
        db.prepare("SELECT * FROM checkpoints ORDER BY thread_id,checkpoint_ns,checkpoint_id")?;
    let mut rows = q.query([])?;
    while let Some(row) = rows.next()? {
        let data = row
            .get_ref("checkpoint")?
            .as_blob()
            .map_err(|_| Error::Payload)?;
        let payload = checkpoint::decode(db, &row.get::<_, String>("type")?, data)?;
        let metadata = match row.get_ref("metadata")? {
            ValueRef::Blob(s) | ValueRef::Text(s) => {
                parse(std::str::from_utf8(s).map_err(|_| Error::Payload)?)?
            }
            ValueRef::Null => json!({}),
            _ => return Err(Error::Payload),
        };
        let parent = scalar(row.get_ref("parent_checkpoint_id")?)?;
        out.append(
            json!({"kind":"checkpoint","key":key(row)?,"parent_id":parent,
            "metadata":metadata,"payload":payload}),
        )?;
    }
    let mut q = db.prepare(if layout.task_path {
        "SELECT * FROM writes ORDER BY thread_id,checkpoint_ns,checkpoint_id,task_path,task_id,idx"
    } else {
        "SELECT *,'' AS task_path FROM writes ORDER BY thread_id,checkpoint_ns,checkpoint_id,task_id,idx"
    })?;
    let mut rows = q.query([])?;
    while let Some(row) = rows.next()? {
        let data = row
            .get_ref("value")?
            .as_blob()
            .map_err(|_| Error::Payload)?;
        let payload = checkpoint::decode(db, &row.get::<_, String>("type")?, data)?;
        out.append(
            json!({"kind":"write","key":key(row)?,"task_path":row.get::<_,String>("task_path")?,
            "task_id":row.get::<_,String>("task_id")?,"index":row.get::<_,i64>("idx")?,
            "channel":row.get::<_,String>("channel")?,"payload":payload}),
        )?;
    }
    Ok(())
}

pub fn write(
    db: &Connection,
    layout: &Layout,
    path: &Path,
    source: &str,
) -> Result<(Value, Value)> {
    let mut out = Archive::new(path)?;
    runs(db, layout, &mut out)?;
    facts(db, &mut out)?;
    points(db, layout, &mut out)?;
    out.close(source)
}
