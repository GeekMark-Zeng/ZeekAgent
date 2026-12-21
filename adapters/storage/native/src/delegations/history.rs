//! Project authenticated historical rows without importing an execution grant.
use super::*;
use crate::history::retained;
use std::collections::BTreeSet;

fn payload(row: &Value, key: &str) -> Result<Value> {
    zeekagent_domain::strict_json(field(row, key)?).map_err(|_| conflict())
}
fn sequence(row: &Value, key: &str) -> Result<u64> {
    row[key]
        .as_u64()
        .filter(|&n| n > 0 && n <= i64::MAX as u64)
        .ok_or_else(conflict)
}

fn scope_owner(db: &Connection, scope: &str, session: &str) -> Result<bool> {
    if let Some(turn) = scope.strip_prefix("turn:") {
        Ok(db
            .prepare_cached("SELECT 1 FROM zeek_turns WHERE id=? AND session_id=?")?
            .exists([turn, session])?)
    } else {
        Ok(db
            .prepare_cached("SELECT 1 FROM zeek_developments WHERE id=? AND session_id=?")?
            .exists([scope, session])?)
    }
}

pub(crate) fn import_history(db: &Connection) -> Result<Vec<String>> {
    if db.is_autocommit() {
        return Err(conflict());
    }
    let mut blockers = BTreeSet::new();
    retained(db, "zeek_task_constraints", |row| {
        let session = field(&row, "session_id")?;
        let key = field(&row, "scope_id")?;
        let payload = payload(&row, "snapshot_json")?;
        let state: core_task::Constraints =
            serde_json::from_value(payload.clone()).map_err(|_| conflict())?;
        if state.scope_id != key
            || state.sequence != state.inputs.len() as u64
            || !scope_owner(db, key, session)?
        {
            return Err(conflict());
        }
        if state.validate().is_err() {
            blockers.insert("task_scope_requires_review".to_owned());
        }
        for source in &state.inputs {
            if !db
                .prepare_cached("SELECT 1 FROM zeek_runs WHERE id=? AND session_id=?")?
                .exists([&source.run_id, session])?
            {
                return Err(conflict());
            }
        }
        db.execute(
            "INSERT INTO zeek_task_constraints(scope_id,session_id,snapshot_json) VALUES(?,?,?)",
            params![key, session, payload.to_string()],
        )?;
        Ok(())
    })?;
    retained(db, "zeek_agent_tasks", |row| {
        let item = payload(&row, "snapshot_json")?;
        let id = field(&row, "id")?;
        let original = field(&row, "run_id")?;
        let run = field(&item, "run_id")?;
        let dev = field(&row, "development_id")?;
        let key = field(&row, "logical_key")?;
        let revision = sequence(&row, "revision")?;
        let generation = sequence(&item, "generation")?;
        if item["id"] != id
            || item["logical_key"] != key
            || item["revision"] != revision
            || item["development_id"] != dev
        {
            return Err(conflict());
        }
        let status: Status =
            serde_json::from_value(item["status"].clone()).map_err(|_| conflict())?;
        let contract: TaskContract =
            serde_json::from_value(item["contract"].clone()).map_err(|_| conflict())?;
        if status.active() || status == Status::Queued || contract.validate().is_err() {
            blockers.insert("delegated_task_requires_review".to_owned());
        }
        if let Some(actor) = item["invocation_id"].as_str()
            && !db
                .prepare_cached(
                    "SELECT 1 FROM zeek_invocations WHERE id=? AND run_id=? AND generation<=?",
                )?
                .exists(params![actor, run, generation])?
        {
            return Err(conflict());
        }
        // The old admission digest stays visible but is not a new native permit.
        // No token, live owner, replayable model state or template is restored.
        if db.execute(
            "INSERT INTO zeek_delegations(id,development_id,original_run_id,logical_key,run_id,generation,
             session_id,workspace_id,working_copy_id,revision,status,permission_revision,admitted_digest,
             invocation_id,lease_epoch,snapshot_json)
             SELECT ?1,d.id,o.id,?2,r.id,?3,s.id,s.workspace_id,s.working_copy_id,?4,?5,
               s.permission_revision,?6,?7,?8,?9 FROM zeek_runs r
             JOIN zeek_runs o ON o.session_id=r.session_id JOIN zeek_sessions s ON s.id=r.session_id
             JOIN zeek_developments d ON d.session_id=s.id
             WHERE d.id=?10 AND o.id=?11 AND r.id=?12 AND r.generation>=?3",
            params![id,key,generation,revision,field(&item,"status")?,digest(&item),
                item["invocation_id"].as_str(),item["execution_epoch"].as_u64().unwrap_or(0),item.to_string(),
                dev,original,run]
        )?!=1{return Err(conflict())}
        Ok(())
    })?;
    retained(db, "zeek_agent_task_events", |row| {
        let data = payload(&row, "payload_json")?;
        let task = field(&row, "task_id")?;
        let dev = field(&row, "development_id")?;
        if data["task_id"] != task
            || !db
                .prepare_cached("SELECT 1 FROM zeek_delegations WHERE id=? AND development_id=?")?
                .exists([task, dev])?
        {
            return Err(conflict());
        }
        db.execute(
            "INSERT INTO zeek_delegation_events(sequence,task_id,development_id,payload_json) VALUES(?,?,?,?)",
            params![sequence(&row,"sequence")?,task,dev,data.to_string()])?;
        Ok(())
    })?;
    retained(db, "zeek_agent_task_messages", |row| {
        let data = payload(&row, "payload_json")?;
        let task = field(&row, "task_id")?;
        if data["task_id"] != task
            || data["id"] != row["id"]
            || !matches!(field(&data, "sender")?, "user" | "coordinator")
        {
            return Err(conflict());
        }
        db.execute(
            "INSERT INTO zeek_delegation_messages(sequence,id,task_id,logical_key,payload_json) VALUES(?,?,?,?,?)",
            params![sequence(&row,"sequence")?,field(&row,"id")?,task,field(&row,"logical_key")?,data.to_string()])?;
        Ok(())
    })?;
    retained(db, "zeek_agent_task_message_receipts", |row| {
        let task = field(&row, "task_id")?;
        let cursor = row["cursor"].as_u64().ok_or_else(conflict)?;
        if cursor != 0
            && !db
                .prepare_cached(
                    "SELECT 1 FROM zeek_delegation_messages WHERE task_id=? AND sequence=?",
                )?
                .exists(params![task, cursor])?
        {
            return Err(conflict());
        }
        db.execute(
            "INSERT INTO zeek_delegation_receipts(task_id,cursor)VALUES(?,?)",
            params![task, cursor],
        )?;
        Ok(())
    })?;
    retained(db, "zeek_agent_task_leases", |row| {
        if !row["owner"].is_null() {
            blockers.insert("active_task_lease_requires_review".into());
        }
        Ok(())
    })?;
    retained(db, "zeek_development_file_ownership", |row| {
        let task = field(&row, "task_id")?;
        let path = field(&row, "path")?;
        if row["active"]==1||row["active"]==true||!db.prepare_cached(
            "SELECT 1 FROM zeek_delegations d,json_each(d.snapshot_json,'$.contract.writable_paths') j
             WHERE d.id=? AND d.development_id=? AND j.value=?"
        )?.exists([task,field(&row,"development_id")?,path])?{
            blockers.insert("task_file_owner_requires_review".into());
        }
        Ok(())
    })?;
    retained(db, "zeek_development_file_reservations", |row| {
        if !restore_reservation(db, &row)? {
            blockers.insert("pending_write_reservation_requires_review".into());
        }
        Ok(())
    })?;
    Ok(blockers.into_iter().collect())
}

fn restore_reservation(db: &Connection, row: &Value) -> Result<bool> {
    let dev = field(row, "development_id")?;
    let path = field(row, "path_key")?;
    let root = field(row, "root_key")?;
    let binding:Option<(String,String,String)>=db.prepare_cached(
        "SELECT w.id,w.canonical_root,h.legacy_identity FROM zeek_workspaces w
         JOIN zeek_history_identities h ON h.workspace_id=w.id AND h.status='available'
            AND h.native_identity=w.root_identity
         JOIN zeek_sessions s ON s.workspace_id=w.id
         JOIN zeek_developments d ON d.session_id=s.id WHERE d.id=? AND d.status NOT IN ('completed','cancelled')"
    )?.query_row([dev],|r|Ok((r.get(0)?,r.get(1)?,r.get(2)?))).optional()?;
    let Some((workspace, dir, meta)) = binding else {
        return Ok(false);
    };
    let identity: Value = serde_json::from_str(&meta)?;
    let canonical = if cfg!(windows) {
        dir.replace('/', "\\").to_lowercase()
    } else {
        dir
    };
    if root != format!("{canonical}:{}:{}", identity["device"], identity["inode"])
        || (path != "." && core_task::leaf(path).is_err())
    {
        return Ok(false);
    }
    let key = if path == "." {
        "*".into()
    } else if cfg!(windows) {
        path.to_lowercase()
    } else {
        path.to_owned()
    };
    let operation:Option<String>=db.prepare_cached(
        "SELECT o.id FROM zeek_operations o JOIN zeek_development_executions x ON x.run_id=o.run_id
         WHERE x.development_id=?1 AND json_extract(o.snapshot_json,'$.target.workspace_id')=?2
           AND json_extract(o.snapshot_json,'$.target.path')=?3 ORDER BY o.rowid DESC LIMIT 1"
    )?.query_row([dev,&workspace,path],|r|r.get(0)).optional()?;
    let Some(op) = operation else {
        return Ok(false);
    };
    db.execute("INSERT INTO zeek_write_owners(workspace_id,path_key,development_id,operation_id) VALUES(?,?,?,?)",
        params![workspace,key,dev,op])?;
    Ok(true)
}
