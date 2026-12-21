//! Recovery reports are observations. Neither a valid source row nor an
//! authenticated backup is a transfer of write permissions into a new epoch.
use super::*;

type Files = BTreeMap<String, Value>;

fn outputs(db: &Connection, task: &str, run: &str, files: &mut Files) -> Result<()> {
    let mut stmt=db.prepare_cached(
        "WITH operations AS (
           SELECT o.id,o.generation,o.updated_at FROM zeek_operations o
           WHERE o.run_id=? AND o.status='succeeded'
             AND json_extract(o.snapshot_json,'$.execution_context.candidate_task_id') IS NULL
             AND coalesce(json_extract(o.snapshot_json,'$.normalized_action.task_candidate'),0)=0
             AND coalesce(json_extract(o.snapshot_json,'$.normalized_action.kind'),'')<>'external_file'
             AND NOT EXISTS(SELECT 1 FROM zeek_invocations i
                WHERE i.id=json_extract(o.snapshot_json,'$.invocation_id')
                 AND json_extract(i.snapshot_json,'$.kind')='subagent')
         ), outputs AS (
           SELECT o.*,f.path,f.after_digest AS digest FROM operations o JOIN zeek_file_intents f ON f.operation_id=o.id
           UNION ALL
           SELECT o.*,c.path,json_extract(c.file_json,'$.after_hash') FROM operations o
            JOIN zeek_capture_links l ON l.operation_id=o.id AND l.stage='after'
            JOIN zeek_capture_changes c ON c.snapshot_id=l.snapshot_id
         ) SELECT id,generation,path,digest FROM outputs ORDER BY updated_at,id,path")?;
    let mut rows = stmt.query([run])?;
    while let Some(row) = rows.next()? {
        let path: String = row.get(2)?;
        if !safe_file(&path) {
            continue;
        }
        let value = json!({"id":digest(&json!([task,path])),"path":path,"last_known":null,"current_state":"unavailable",
            "backup":{"receipt_id":row.get::<_,String>(0)?,"generation":row.get::<_,i64>(1)?,
                "run_id":run,"digest":row.get::<_,Option<String>>(3)?}});
        crate::configuration::validate_api("HyperRestoreFile", &value)?;
        files.insert(path, value);
    }
    Ok(())
}

fn facts(db: &Connection, goal: &str, id: &str) -> Result<(Value, Files)> {
    let raw:String=db.prepare_cached(
      "SELECT json_object('workspace_id',w.id,'workspace_name',w.display_name,'workspace_root',w.canonical_root,
          'root_identity',json(w.root_identity),'location_epoch',w.location_epoch,
          'workspace_available',json(iif(w.archived_at IS NULL AND w.deleted_at IS NULL,'true','false')),
          'management_state',t.management_state,'dispatch_state',t.state,'intent',t.intent,
          'input_revision',t.input_revision,'session_id',t.session_id,'detail',json(t.detail_json),
          'linked',json(iif(EXISTS(SELECT 1 FROM zeek_hyper_dependencies e
            WHERE e.objective_id=t.objective_id AND (e.upstream=t.id OR e.downstream=t.id)) OR
             EXISTS(SELECT 1 FROM zeek_hyper_file_rules f WHERE f.objective_id=t.objective_id
               AND (f.producer_workspace_id=w.id OR f.recipient_workspace_id=w.id)),'true','false')))
       FROM zeek_hyper_work_items t JOIN zeek_workspaces w ON w.id=t.workspace_id
       WHERE t.id=? AND t.objective_id=?")?.query_row([id,goal],|r|r.get(0))?;
    let mut base: Value = serde_json::from_str(&raw)?;
    let map = base.as_object_mut().ok_or_else(Error::unavailable)?;
    let settings = map.remove("detail").ok_or_else(Error::unavailable)?;
    let location = map
        .remove("location_epoch")
        .ok_or_else(Error::unavailable)?;
    let identity = map.remove("root_identity").ok_or_else(Error::unavailable)?;
    let linked = map.remove("linked") == Some(json!(true));
    base["workspace_binding"] = json!(digest(&json!([base["workspace_root"], identity, location])));
    base["scope_digest"] = json!(digest(&json!([id, goal, base, settings])));
    base["outcome"] = settings["outcome"].clone();
    base["closure"] = settings["closure"].clone();
    let mut files = Files::new();
    let mut pending = 0;
    let mut succeeded = 0;
    let mut count = 0;
    let mut open = false;
    let mut runs=db.prepare_cached(
      "WITH owned AS (SELECT run_id FROM zeek_hyper_instructions WHERE work_item_id=?1 AND objective_id=?2
         UNION SELECT run_id FROM zeek_hyper_work_items WHERE id=?1 AND objective_id=?2)
       SELECT r.id,r.generation,r.status,sum(iif(o.status='succeeded',1,0)),
          sum(iif(o.status IN('unknown','running') OR p.status IN('starting','running','stopping','recovery_required'),1,0)),
          min(iif(o.status IN('unknown','running') OR p.status IN('starting','running','stopping','recovery_required'),
            o.id,NULL))
       FROM owned x JOIN zeek_runs r ON r.id=x.run_id
        JOIN zeek_sessions s ON s.id=r.session_id AND s.workspace_id=?3
        LEFT JOIN zeek_operations o ON o.run_id=r.id
        LEFT JOIN zeek_processes p ON p.operation_id=o.id AND p.run_id=r.id
        GROUP BY r.id ORDER BY r.created_at,r.id")?;
    let workspace = field(&base, "workspace_id")?.to_owned();
    let mut rows = runs.query([id, goal, &workspace])?;
    while let Some(row) = rows.next()? {
        let run: String = row.get(0)?;
        let status: String = row.get(2)?;
        open |= !matches!(status.as_str(), "failed" | "succeeded" | "cancelled");
        succeeded += row.get::<_, i64>(3)?;
        pending += row.get::<_, i64>(4)?;
        if let Some(op) = row.get::<_, Option<String>>(5)? {
            base["unsettled_operation_id"] = json!(op);
        }
        count += 1;
        base["run_id"] = json!(run);
        base["run_status"] = json!(status);
        base["generation"] = json!(row.get::<_, i64>(1)?);
        outputs(db, id, &run, &mut files)?;
    }
    base["succeeded_operations"] = json!(succeeded);
    base["unsettled_operations"] = json!(pending);
    base["run_count"] = json!(count);
    base["published_files"] = json!(files.len());
    base["execution_recorded"] = json!(count > 0);
    let reason = if pending > 0 {
        "unknown_effects"
    } else if base["intent"] == "stopped" || base["management_state"] != "managed" {
        "stopped"
    } else if base["workspace_available"] != true || settings["location_epoch"] != location {
        "workspace_changed"
    } else if open {
        "requires_reconciliation"
    } else if count > 0 {
        "execution_recorded"
    } else if linked {
        "dependency_review_required"
    } else {
        "history_unavailable"
    };
    let doc = json!({"task_id":id,"reason":reason,"backup":base,"last_known":null,
        "file_count":files.len(),"permission_ceiling":settings["permission_ceiling"]});
    crate::configuration::validate_api("HyperRestoreTaskReview", &doc)?;
    Ok((doc, files))
}

fn stamp(header: &Value, tasks: &BTreeMap<String, (Value, Files)>) -> String {
    let mut content = header.clone();
    content["review_digest"] = Value::Null;
    digest(&json!([content, tasks]))
}

/// Offline imports do not have a second independently authenticated current
/// database. Label that explicitly; never synthesize an equality comparison.
pub(crate) fn restore(db: &Connection, req: &Call, goal: &str) -> Result<()> {
    if db.is_autocommit() || req.epoch.is_empty() {
        return Err(denied());
    }
    let (id, intent, revision): (String, String, i64) = db
        .prepare_cached(
            "SELECT restore_id,intent,input_revision FROM zeek_hyper_objectives
          WHERE id=? AND review_required=1 AND restore_id IS NOT NULL",
        )?
        .query_row([goal], |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?)))
        .optional()?
        .ok_or_else(Error::missing)?;
    let mut tasks = BTreeMap::new();
    let mut stmt =
        db.prepare_cached("SELECT id FROM zeek_hyper_work_items WHERE objective_id=? ORDER BY id")?;
    for task in stmt.query_map([goal], |r| r.get::<_, String>(0))? {
        let key = task?;
        let item = facts(db, goal, &key)?;
        tasks.insert(key, item);
    }
    let priority = [
        "unknown_effects",
        "requires_reconciliation",
        "workspace_changed",
        "execution_recorded",
        "dependency_review_required",
        "stopped",
        "history_unavailable",
    ];
    let reason = priority
        .iter()
        .find(|&&k| tasks.values().any(|(item, _)| item["reason"] == k))
        .copied()
        .unwrap_or("history_unavailable");
    let eligibility = if intent == "stopped" && reason != "unknown_effects" {
        "stopped"
    } else {
        reason
    };
    let mut header = json!({"objective_id":goal,"database_epoch":req.epoch,"restore_id":id,"restored_at":req.now,
        "comparison":"original_unavailable","eligibility":eligibility,"backup_intent":intent,
        "last_known_intent":null,"backup_input_revision":revision,"last_known_input_revision":null,
        "task_count":tasks.len()});
    let seal = stamp(&header, &tasks);
    header["review_digest"] = json!(seal);
    crate::configuration::validate_api("HyperRestoreReview", &header)?;
    db.execute(
        "INSERT INTO zeek_hyper_restore_reviews(objective_id,restore_id,header_json,digest)
       VALUES(?,?,?,?)",
        params![goal, id, header.to_string(), seal],
    )?;
    for (key, (doc, files)) in tasks {
        db.execute(
            "INSERT INTO zeek_hyper_restore_tasks(objective_id,task_id,snapshot_json)
            VALUES(?,?,?)",
            params![goal, key, doc.to_string()],
        )?;
        for file in files.into_values() {
            db.execute(
                "INSERT INTO zeek_hyper_restore_files(objective_id,task_id,file_id,snapshot_json)
                VALUES(?,?,?,?)",
                params![goal, key, field(&file, "id")?, file.to_string()],
            )?;
        }
    }
    Ok(())
}

pub(crate) fn after_backup_restore(db: &Connection, epoch: &str) -> Result<()> {
    if db.is_autocommit()
        || !db
            .prepare_cached("SELECT 1 FROM native_profile WHERE id=1 AND epoch=?")?
            .exists([epoch])?
    {
        return Err(denied());
    }
    let mut req = Call::new("backupRestore");
    req.epoch = epoch.into();
    db.execute_batch(
        "DELETE FROM zeek_hyper_restore_files; DELETE FROM zeek_hyper_restore_tasks;
       DELETE FROM zeek_hyper_restore_reviews;
       UPDATE zeek_hyper_file_grants SET status='review_required' WHERE status='active';",
    )?;
    db.execute(
        "UPDATE zeek_hyper_file_rules SET status='review_required',version=version+1,updated_at=?
        WHERE status='active'",
        [&req.now],
    )?;
    let goals = db
        .prepare_cached(
            "SELECT id FROM zeek_hyper_objectives WHERE closure='open' OR review_required=1",
        )?
        .query_map([], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    for goal in goals {
        db.execute(
            "UPDATE zeek_hyper_objectives SET review_required=1,restore_id=?,version=version+1,
           control_epoch=control_epoch+1 WHERE id=?",
            params![new_id("restore"), goal],
        )?;
        restore(db, &req, &goal)?;
    }
    Ok(())
}

pub(super) fn handle(db: &Connection, req: &Call) -> Result<Reply> {
    let goal = path(req, "objective_id")?;
    visible(db, goal)?;
    let (raw,seal):(String,String)=db.prepare_cached(
        "SELECT r.header_json,r.digest FROM zeek_hyper_restore_reviews r JOIN zeek_hyper_objectives g
           ON g.id=r.objective_id AND g.restore_id=r.restore_id WHERE g.id=?"
    )?.query_row([goal],|r|Ok((r.get(0)?,r.get(1)?))).optional()?.ok_or_else(Error::missing)?;
    let mut header: Value = serde_json::from_str(&raw)?;
    let mut tasks = BTreeMap::new();
    let mut task_rows = db.prepare_cached(
        "SELECT task_id,snapshot_json FROM zeek_hyper_restore_tasks
        WHERE objective_id=? ORDER BY task_id",
    )?;
    let mut rows = task_rows.query([goal])?;
    while let Some(row) = rows.next()? {
        let task: String = row.get(0)?;
        let snapshot: Value = serde_json::from_str(&row.get::<_, String>(1)?)?;
        let mut files = Files::new();
        let mut file_rows = db.prepare_cached(
            "SELECT file_id,snapshot_json FROM zeek_hyper_restore_files
           WHERE objective_id=? AND task_id=? ORDER BY file_id",
        )?;
        let mut found = file_rows.query([goal, &task])?;
        while let Some(result) = found.next()? {
            let file: Value = serde_json::from_str(&result.get::<_, String>(1)?)?;
            if file["id"] != result.get::<_, String>(0)?
                || files
                    .insert(field(&file, "path")?.to_owned(), file)
                    .is_some()
            {
                return Err(Error::unavailable());
            }
        }
        if snapshot["task_id"] != task || snapshot["file_count"] != files.len() {
            return Err(Error::unavailable());
        }
        tasks.insert(task, (snapshot, files));
    }
    if header["objective_id"] != goal
        || header["database_epoch"] != req.epoch
        || header["review_digest"] != seal
        || seal != stamp(&header, &tasks)
    {
        return Err(conflict("restore_review_changed"));
    }
    if req.operation == "listHyperRestoreFiles" {
        let (_, files) = tasks
            .remove(path(req, "task_id")?)
            .ok_or_else(Error::missing)?;
        let id = query(req, "file_id");
        let all = files
            .into_values()
            .filter(|f| id.is_none_or(|k| f["id"] == k))
            .collect();
        return Ok(ok(page(db, req, all)?));
    }
    let all = tasks.into_values().map(|(item, _)| item).collect();
    let mut results = page(db, req, all)?;
    header["items"] = results["items"].take();
    header["next_cursor"] = results["next_cursor"].take();
    Ok(ok(header))
}
