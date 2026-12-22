//! File authority originates only from a user input. A planning result can
//! bind a declared edge but cannot add, broaden or rename a designation.
use super::*;

fn endpoint(db: &Connection, id: &str) -> Result<i64> {
    db.prepare_cached(
        "SELECT location_epoch FROM zeek_workspaces
        WHERE id=? AND archived_at IS NULL AND deleted_at IS NULL",
    )?
    .query_row([id], |r| r.get(0))
    .optional()?
    .ok_or_else(|| conflict("workspace_unavailable"))
}

pub(in crate::hyper) fn validate(db: &Connection, rules: &Value) -> Result<()> {
    if rules.is_null() {
        return Ok(());
    }
    let rows = rules
        .as_array()
        .ok_or_else(|| invalid("invalid_file_handoffs"))?;
    let mut seen = BTreeSet::new();
    for row in rows {
        crate::configuration::validate_api("HyperFileHandoff", row)?;
        let from = field(row, "producer_workspace_id")?;
        let to = field(row, "recipient_workspace_id")?;
        if from == to {
            return Err(invalid("distinct_workspaces_required"));
        }
        let file = field(row, "path")?;
        if !safe_file(file)
            || row["required_result"]
                .as_str()
                .is_some_and(|s| s.trim().is_empty())
        {
            return Err(invalid("invalid_handoff_path_or_purpose"));
        }
        let purpose = row["required_result"].as_str().map(str::trim);
        if !seen.insert((from, to, file.to_uppercase().to_lowercase(), purpose)) {
            return Err(invalid("duplicate_file_handoff"));
        }
        endpoint(db, from)?;
        endpoint(db, to)?;
    }
    Ok(())
}

pub(in crate::hyper) fn register(
    db: &Connection,
    req: &Call,
    goal: &str,
    input: &str,
    body: &Value,
) -> Result<()> {
    if body["file_handoffs"].is_null() {
        return Ok(());
    }
    validate(db, &body["file_handoffs"])?;
    let actual:String=db.prepare_cached(
        "SELECT request_json FROM zeek_hyper_inputs WHERE id=? AND objective_id=? AND issuer_kind='user'"
    )?.query_row([input,goal],|r|r.get(0)).optional()?.ok_or_else(denied)?;
    let retained: Value = serde_json::from_str(&actual)?;
    if &retained != body || db.is_autocommit() || req.epoch.is_empty() {
        return Err(denied());
    }
    for (n, row) in body["file_handoffs"]
        .as_array()
        .ok_or_else(denied)?
        .iter()
        .enumerate()
    {
        let from = field(row, "producer_workspace_id")?;
        let to = field(row, "recipient_workspace_id")?;
        db.execute("INSERT INTO zeek_hyper_file_rules(id,version,objective_id,input_id,ordinal,producer_workspace_id,
            recipient_workspace_id,producer_epoch,recipient_epoch,path,required_result,status,origin_epoch,
            created_at,updated_at) VALUES(?,1,?,?,?,?,?,?,?,?,?,'active',?,?,?)",
            params![new_id("hrule"),goal,input,n,from,to,endpoint(db,from)?,endpoint(db,to)?,
                field(row,"path")?,row["required_result"].as_str().map(str::trim),req.epoch,req.now,req.now])?;
    }
    Ok(())
}

fn public(row: &rusqlite::Row<'_>) -> rusqlite::Result<Value> {
    Ok(
        json!({"id":row.get::<_,String>(0)?,"version":row.get::<_,u64>(1)?,"status":row.get::<_,String>(2)?,
        "producer_workspace_id":row.get::<_,String>(3)?,"recipient_workspace_id":row.get::<_,String>(4)?,
        "path":row.get::<_,String>(5)?,"required_result":row.get::<_,Option<String>>(6)?,
        "producer_name":row.get::<_,String>(7)?,"recipient_name":row.get::<_,String>(8)?}),
    )
}

const PUBLIC:&str="SELECT r.id,r.version,r.status,r.producer_workspace_id,r.recipient_workspace_id,
    r.path,r.required_result,coalesce(f.display_name,r.producer_workspace_id),coalesce(t.display_name,r.recipient_workspace_id)
    FROM zeek_hyper_file_rules r LEFT JOIN zeek_workspaces f ON f.id=r.producer_workspace_id
    LEFT JOIN zeek_workspaces t ON t.id=r.recipient_workspace_id";

pub(in crate::hyper) fn list(db: &Connection, goal: &str, input: &str) -> Result<Vec<Value>> {
    let sql = format!("{PUBLIC} WHERE r.objective_id=? AND r.input_id=? ORDER BY r.ordinal");
    Ok(db
        .prepare_cached(&sql)?
        .query_map([goal, input], public)?
        .collect::<rusqlite::Result<Vec<_>>>()?)
}

pub(in crate::hyper) fn attach(db: &Connection, req: &Call, goal: &str, input: &str) -> Result<()> {
    // Bind ambiguous directions too, marked unresolved. Such an edge cannot
    // be released by the ordinary dependency path, even after withdrawal.
    let rows = list(db, goal, input)?;
    if rows.is_empty() {
        return Ok(());
    }
    let mut matches = BTreeMap::<String, Vec<String>>::new();
    let mut totals = BTreeMap::<String, usize>::new();
    for row in rows {
        let key = field(&row, "id")?;
        let selected=db.prepare_cached(
           "SELECT e.id FROM zeek_hyper_dependencies e JOIN zeek_hyper_work_items p ON p.id=e.upstream
              JOIN zeek_hyper_work_items c ON c.id=e.downstream
             WHERE p.objective_id=?1 AND c.objective_id=?1 AND e.objective_id=?1
               AND p.source_input_id=?2 AND c.source_input_id=?2
               AND p.workspace_id=?3 AND c.workspace_id=?4
               AND (?5 IS NULL OR e.required_result=?5) ORDER BY e.id")?
            .query_map(params![goal,input,field(&row,"producer_workspace_id")?,
                field(&row,"recipient_workspace_id")?,row["required_result"].as_str()],|r|r.get::<_,String>(0))?
            .collect::<rusqlite::Result<Vec<_>>>()?;
        totals.insert(key.into(), selected.len());
        for edge in selected {
            matches.entry(edge).or_default().push(key.into());
        }
    }
    for (edge, rules) in matches {
        for id in &rules {
            let resolved = rules.len() == 1 && totals[id] == 1;
            db.execute(
                "INSERT INTO zeek_hyper_file_edges(rule_id,edge_id,resolved) VALUES(?,?,?)",
                params![id, edge, resolved],
            )?;
        }
    }
    if !totals.is_empty() {
        event(
            db,
            req,
            "hyper.input.changed",
            json!({"objective_id":goal,"input_id":input}),
        )?;
    }
    Ok(())
}

pub(super) fn withdraw(db: &Connection, req: &Call) -> Result<Reply> {
    let goal = path(req, "objective_id")?;
    let id = path(req, "rule_id")?;
    visible(db, goal)?;
    let sql = format!("{PUBLIC} WHERE r.objective_id=? AND r.id=?");
    let mut row = db
        .prepare_cached(&sql)?
        .query_row([goal, id], public)
        .optional()?
        .ok_or_else(Error::missing)?;
    let v = row["version"].as_i64().ok_or_else(denied)?;
    version(req, v)?;
    if row["status"] != "active" || objectives::get(db, goal)?["review_required"] == true {
        return Err(conflict("handoff_not_active"));
    }
    let input: String = db
        .query_row(
            "UPDATE zeek_hyper_file_rules SET status='revoked',version=version+1,updated_at=?
           WHERE id=? AND status='active' AND version=? AND origin_epoch=? RETURNING input_id",
            params![req.now, id, v, req.epoch],
            |r| r.get(0),
        )
        .optional()?
        .ok_or_else(denied)?;
    revoke(db, req, goal, &[id], None, "revoked")?;
    row["version"] = json!(v + 1);
    row["status"] = json!("revoked");
    event(
        db,
        req,
        "hyper.input.changed",
        json!({"objective_id":goal,"input_id":input}),
    )?;
    objectives::changed(db, req, goal)?;
    Ok(ok(row).version(v + 1))
}

pub(in crate::hyper) fn revoke_run(db: &Connection, req: &Call, run: &str) -> Result<()> {
    let Some(goal) = db
        .prepare_cached("SELECT objective_id FROM zeek_hyper_work_items WHERE run_id=?")?
        .query_row([run], |r| r.get::<_, String>(0))
        .optional()?
    else {
        return Ok(());
    };
    revoke(db, req, &goal, &[], Some(run), "revoked")
}

pub(in crate::hyper) fn rebind(
    db: &Connection,
    req: &Call,
    goal: &str,
    task: &str,
    run: &str,
) -> Result<()> {
    revoke(db, req, goal, &[], Some(run), "superseded")?;
    db.execute("UPDATE zeek_hyper_dependencies SET evidence_json=json_remove(
           json_set(evidence_json,'$.state','available'),'$.receipt_id')
         WHERE downstream=? AND objective_id=? AND json_extract(evidence_json,'$.handoff.id') IS NOT NULL",
        [task,goal])?;
    Ok(())
}

pub(super) fn revoke(
    db: &Connection,
    req: &Call,
    goal: &str,
    rules: &[&str],
    run: Option<&str>,
    status: &str,
) -> Result<()> {
    let mut stale = BTreeSet::new();
    let records=db.prepare_cached(
       "SELECT g.id FROM zeek_hyper_file_grants g JOIN zeek_hyper_file_rules r ON r.id=g.rule_id
          JOIN zeek_hyper_work_items t ON t.id=g.recipient_item_id
         WHERE r.objective_id=?1 AND g.status='active' AND (r.id IN (SELECT value FROM json_each(?2))
            OR (g.run_id=?3 OR (?4 AND t.run_id=?3)))")?
       .query_map(params![goal,serde_json::to_string(rules)?,run,status!="superseded"],|r|r.get::<_,String>(0))?
       .collect::<rusqlite::Result<Vec<_>>>()?;
    for id in records {
        stale.insert(id.clone());
        let mut linked =
            db.prepare_cached("SELECT grant_id FROM zeek_hyper_file_ancestors WHERE source_id=?")?;
        for row in linked.query_map([id], |r| r.get::<_, String>(0))? {
            stale.insert(row?);
        }
    }
    if stale.is_empty() {
        return Ok(());
    }
    let mut impacted = BTreeSet::new();
    for id in stale {
        let Some((task, edge)) = db
            .prepare_cached(
                "UPDATE zeek_hyper_file_grants SET status=? WHERE id=? AND status='active'
             RETURNING recipient_item_id,edge_id",
            )?
            .query_row([status, &id], |r| {
                Ok((r.get::<_, String>(0)?, r.get::<_, String>(1)?))
            })
            .optional()?
        else {
            continue;
        };
        db.execute(
            "DELETE FROM zeek_retention_pins WHERE owner_kind='hyper_grant' AND owner_id=?",
            [&id],
        )?;
        db.execute(
            "UPDATE zeek_hyper_dependencies SET evidence_json=NULL WHERE id=?
            AND json_extract(evidence_json,'$.handoff.id')=?",
            [&edge, &id],
        )?;
        impacted.insert(task);
    }
    for task in impacted {
        let running: Option<String> = db
            .prepare_cached(
                "SELECT r.id FROM zeek_runs r JOIN zeek_hyper_work_items t ON r.id=t.run_id
                WHERE t.id=? AND t.management_state='managed' AND r.status IN
                  ('queued','running','paused','waiting_approval','waiting_input')",
            )?
            .query_row([&task], |row| row.get(0))
            .optional()?;
        if let Some(id) = running {
            objectives::stop_run(db, req, &id)?;
        }
        db.execute("UPDATE zeek_hyper_work_items SET version=version+1,ready_since=NULL,
           state=CASE WHEN run_id IS NULL AND state='ready' THEN 'waiting_dependency' ELSE state END,
           detail_json=json_set(detail_json,'$.closure','incomplete','$.dispatch_reason','handoff_review_required')
           WHERE id=? AND objective_id=?",[&task,goal])?;
        db.execute("UPDATE zeek_hyper_requirements SET state='evidence_stale',
            detail_json=json_remove(detail_json,'$.evidence','$.peer_evidence','$.last_joint_attempt')
            WHERE objective_id=?1 AND state IN('local_verified','joint_verified','joint_evidence_required')
              AND (owner_task_id=?2 OR EXISTS(SELECT 1 FROM json_each(detail_json,'$.participants') p
                     WHERE json_extract(p.value,'$.task_id')=?2))",params![goal,task])?;
        event(
            db,
            req,
            "hyper.task.changed",
            json!({"objective_id":goal,"task_id":task}),
        )?;
    }
    db.execute(
        "UPDATE zeek_hyper_objectives SET closure='open',summary_json=NULL,
       requirements_revision=requirements_revision+1 WHERE id=?",
        [goal],
    )?;
    validity::refresh(db, req, goal)?;
    Ok(())
}
