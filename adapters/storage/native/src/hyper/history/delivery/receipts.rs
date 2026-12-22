//! Reused validation is only historical evidence. Tie the process to the same
//! session, development and working copy, and compare every frozen input with
//! the delivered snapshot. Neither an ID nor a zero exit code is sufficient.
use super::*;

fn identical_inputs(db: &Connection, action: &Value, delivered: &str) -> Result<bool> {
    let Some(paths) = action["closed_input_paths"]
        .as_array()
        .filter(|p| !p.is_empty())
    else {
        return Ok(false);
    };
    let original = field(action, "snapshot_digest")?;
    let mut stmt=db.prepare_cached(
        "SELECT f.path,d.path IS NOT NULL AND d.hash=f.hash AND d.size=f.size AND d.executable=f.executable
         FROM zeek_history_snapshot_files f
         LEFT JOIN zeek_history_snapshot_files d ON d.manifest_digest=? AND d.path=f.path
         WHERE f.manifest_digest=? AND f.hash IS NOT NULL")?;
    let mut requested = paths
        .iter()
        .filter_map(|v| v.as_str())
        .collect::<BTreeSet<_>>();
    if requested.len() != paths.len() {
        return Ok(false);
    }
    let mut rows = stmt.query([delivered, original])?;
    while let Some(row) = rows.next()? {
        if !row.get::<_, bool>(1)? || !requested.remove(row.get::<_, String>(0)?.as_str()) {
            return Ok(false);
        }
    }
    Ok(requested.is_empty())
}

pub(super) fn backed(db: &Connection, run: &Value, snap: &Value, receipt: &Value) -> Result<bool> {
    if receipt["status"] != "exited"
        || receipt["termination_reason"] != "completed"
        || receipt["exit_code"] != 0
    {
        return Ok(false);
    }
    let id = field(receipt, "process_id")?;
    let mut q=db.prepare_cached(
        "SELECT p.snapshot_json,o.snapshot_json,r.id,s.working_copy_id
           FROM zeek_processes p JOIN zeek_operations o ON p.operation_id=o.id AND o.run_id=p.run_id
           JOIN zeek_runs r ON r.id=p.run_id AND r.generation=o.generation
           JOIN zeek_development_executions e ON e.run_id=r.id AND e.development_id=?3
           JOIN zeek_sessions s ON s.id=r.session_id AND s.working_copy_id=p.working_copy_id
           JOIN zeek_config_snapshots c ON r.config_snapshot_id=c.id
             AND c.digest=json_extract(r.snapshot_json,'$.config_digest')
           WHERE p.id=?1 AND p.status='exited' AND o.status='succeeded' AND r.session_id=?2
             AND json_extract(r.snapshot_json,'$.development_id')=?3
             AND json_extract(c.snapshot_json,'$.development_id')=?3
             AND json_extract(c.snapshot_json,'$.workspace_id')=s.workspace_id
             AND json_extract(p.snapshot_json,'$.generation')=o.generation
             AND json_extract(p.snapshot_json,'$.operation_id')=o.id
             AND json_extract(p.snapshot_json,'$.run_id')=r.id
             AND json_extract(p.snapshot_json,'$.invocation_id')=json_extract(o.snapshot_json,'$.invocation_id')
             AND json_extract(o.snapshot_json,'$.action_digest')=json_extract(p.snapshot_json,'$.command_digest')")?;
    let mut rows = q.query(params![
        id,
        field(run, "session_id")?,
        field(run, "development_id")?
    ])?;
    let Some(row) = rows.next()? else {
        return Ok(false);
    };
    let p: Value = serde_json::from_str(&row.get::<_, String>(0)?)?;
    let op: Value = serde_json::from_str(&row.get::<_, String>(1)?)?;
    let previous: String = row.get(2)?;
    let copy: String = row.get(3)?;
    if p["id"] != id
        || op["run_id"] != previous
        || op["id"] != p["operation_id"]
        || p["execution_context"] != op["execution_context"]
        || p["execution_context"]["working_copy_id"] != copy
        || p["status"] != "exited"
        || p["finished_at"].as_str().is_none_or(str::is_empty)
        || op["result"]["process_id"] != id
        || [
            "termination_reason",
            "exit_code",
            "stdout_artifact_id",
            "stderr_artifact_id",
        ]
        .iter()
        .any(|k| p[k] != receipt[k] || op["result"][k] != p[k])
    {
        return Ok(false);
    }
    if previous == run["id"] {
        return Ok(true);
    }
    if receipt["execution_origin"] != "reused" {
        return Ok(false);
    }
    let action = &op["normalized_action"];
    if action["execution_scope"] != "readonly_snapshot"
        || action["before_snapshot_id"] != action["after_snapshot_id"]
        || action["before_snapshot_id"] != op["result"]["before_snapshot_id"]
        || action["after_snapshot_id"] != op["result"]["after_snapshot_id"]
        || !matches!(
            action["tool"].as_str(),
            Some("run_validation" | "run_browser")
        )
        || action["verification_capture_config_digest"] != snap["capture_config_digest"]
        || !snap["capture_config_digest"].is_string()
    {
        return Ok(false);
    }
    if !db
        .prepare_cached(
            "SELECT 1 FROM zeek_snapshots s JOIN zeek_snapshots d ON s.workspace_id=d.workspace_id
           WHERE s.id=? AND d.id=? AND json_extract(s.snapshot_json,'$.manifest.digest')=?
            AND json_extract(d.snapshot_json,'$.manifest.digest')=?",
        )?
        .exists(params![
            action["before_snapshot_id"].as_str(),
            snap["snapshot_id"].as_str(),
            action["snapshot_digest"].as_str(),
            snap["digest"].as_str()
        ])?
    {
        return Ok(false);
    }
    for stream in ["stdout", "stderr"] {
        if !db.prepare_cached(
            "SELECT 1 FROM zeek_artifacts WHERE id=? AND json_extract(snapshot_json,'$.status')='ready'
               AND json_extract(snapshot_json,'$.origin.kind')='process'
               AND json_extract(snapshot_json,'$.origin.stream')=? AND json_extract(snapshot_json,'$.origin.complete')=1
               AND json_extract(snapshot_json,'$.origin.process_id')=? AND json_extract(snapshot_json,'$.origin.run_id')=?"
        )?.exists(params![p[format!("{stream}_artifact_id")].as_str(),stream,id,previous])?{return Ok(false)}
    }
    identical_inputs(db, action, field(snap, "digest")?)
}

#[cfg(test)]
mod tests {
    use super::*;
    fn loaded() -> Connection {
        let db = Connection::open_in_memory().unwrap();
        db.execute_batch("CREATE TABLE zeek_history_snapshot_files(manifest_digest,path,hash,size,executable);
            INSERT INTO zeek_history_snapshot_files VALUES('before','test.py','a',4,0),('before','module.py','b',8,0),
            ('after','test.py','a',4,0),('after','module.py','b',8,0),('after','note.md','other',3,0)").unwrap();
        db
    }
    fn action() -> Value {
        json!({"closed_input_paths":["test.py","module.py"],"snapshot_digest":"before"})
    }
    #[test]
    fn unrelated_files_do_not_invalidate_a_closed_capture() {
        assert!(identical_inputs(&loaded(), &action(), "after").unwrap())
    }
    #[test]
    fn a_different_executable_bit_invalidates_reuse() {
        let db = loaded();
        db.execute("UPDATE zeek_history_snapshot_files SET executable=1 WHERE manifest_digest='after' AND path='test.py'",[]).unwrap();
        assert!(!identical_inputs(&db, &action(), "after").unwrap())
    }
    #[test]
    fn an_incomplete_file_list_cannot_hide_a_dependency() {
        let mut data = action();
        data["closed_input_paths"] = json!(["test.py"]);
        assert!(!identical_inputs(&loaded(), &data, "after").unwrap())
    }
}
