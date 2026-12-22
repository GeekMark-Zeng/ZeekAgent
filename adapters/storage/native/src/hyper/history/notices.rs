//! Only previously visible notices re-enter the transcript. Never regenerate
//! historical alerts from replayed events or infer unread from wall time.
use super::*;

fn sources(db: &Connection, row: &Value, data: &Value) -> Result<Vec<Value>> {
    let goal = field(row, "objective_id")?;
    let key = field(row, "subject_id")?;
    if row["purpose"] == "workspace_report" {
        let raw:Option<String>=db.prepare_cached(
            "SELECT r.detail_json FROM zeek_hyper_workspace_reports r
             JOIN zeek_hyper_work_items t ON r.work_item_id=t.id AND t.management_state<>'source_retired'
             WHERE r.id=? AND r.objective_id=?")?.query_row([key,goal],|r|r.get(0)).optional()?;
        return raw
            .map(|s| {
                Ok(vec![reports::notification_source(&serde_json::from_str(
                    &s,
                )?)])
            })
            .unwrap_or(Ok(vec![]));
    }
    if row["purpose"] == "workspace_choice" {
        let Ok(target) = targets::get(db, goal, key) else {
            return Ok(vec![]);
        };
        return Ok(vec![
            json!({"kind":"target","id":key,"version":target["version"],"label":target["outcome"]}),
        ]);
    }
    if row["purpose"] == "final" {
        let raw: Option<String> = db
            .prepare_cached(
                "SELECT results_json FROM zeek_hyper_deliveries WHERE id=? AND objective_id=?",
            )?
            .query_row([field(row, "id")?, goal], |r| r.get(0))
            .optional()?;
        let Some(raw) = raw else { return Ok(vec![]) };
        let values: Vec<Value> = serde_json::from_str(&raw)?;
        let mut sources = Vec::new();
        let mut seen = BTreeSet::new();
        for v in values {
            if let Some(id) = v["reply"]["id"].as_str()
                && seen.insert(id.to_owned())
            {
                let mut source = v["reply"].clone();
                source["kind"] = json!("message");
                sources.push(source)
            }
        }
        return Ok(sources);
    }
    if let Some(id) = data["task_id"].as_str() {
        let item = super::super::tasks::get(db, id)?;
        if item["objective_id"] != goal || item["management_state"] == "source_retired" {
            return Ok(vec![]);
        }
        let mut source = copy(&item, &["workspace_id", "workspace_name", "session_id"]);
        source["task_id"] = json!(id);
        let mut current = copy(data, &["run_id", "generation", "milestone", "count"]);
        if let Some(run) = data["run_id"].as_str() {
            let ver: Option<i64> = db
                .prepare_cached(
                    "SELECT version FROM zeek_runs WHERE id=? AND session_id=? AND generation>=?",
                )?
                .query_row(
                    params![
                        run,
                        item["session_id"].as_str(),
                        data["generation"].as_i64().unwrap_or(1)
                    ],
                    |r| r.get(0),
                )
                .optional()?;
            let Some(ver) = ver else { return Ok(vec![]) };
            let kind = row["purpose"]
                .as_str()
                .filter(|v| matches!(*v, "approval" | "question"))
                .unwrap_or("run");
            current["id"] = json!(if kind == "run" { run } else { key });
            current["version"] = json!(if kind == "run" {
                ver
            } else {
                data["version"].as_i64().unwrap_or(1)
            });
            current["kind"] = json!(kind);
            source
                .as_object_mut()
                .ok_or_else(bad)?
                .append(current.as_object_mut().ok_or_else(bad)?);
            return Ok(vec![source]);
        }
    }
    Ok(vec![])
}

pub(super) fn restore(db: &Connection) -> Result<()> {
    crate::history::retained(db, "zeek_hyper_notifications", |r| {
        if !matches!(r["status"].as_str(), Some("published" | "restore_history")) {
            return Ok(());
        }
        let goal = field(&r, "objective_id")?;
        let id = field(&r, "id")?;
        let subject = field(&r, "subject_id")?;
        let purpose = field(&r, "purpose")?;
        let published = field(&r, "updated_at")?;
        let data = decode(&r["source_refs"])?;
        let refs = sources(db, &r, &data)?;
        let state = if r["status"] == "restore_history" {
            "review_required"
        } else {
            match purpose {
                "question" | "approval" => {
                    let table = if purpose == "approval" {
                        "zeek_approvals"
                    } else {
                        "zeek_run_questions"
                    };
                    if db
                        .prepare_cached(&format!(
                            "SELECT 1 FROM {table} WHERE id=? AND status='pending'"
                        ))?
                        .exists([subject])?
                    {
                        "pending"
                    } else {
                        "resolved"
                    }
                }
                "workspace_choice" => {
                    if targets::get(db, goal, subject).is_ok_and(|t| t["state"] != "registered") {
                        "pending"
                    } else {
                        "resolved"
                    }
                }
                "workspace_report" if refs.is_empty() => "unavailable",
                "blocked" => "review_required",
                "final" | "stage" | "workspace_report" | "execution_summary" | "milestone" => {
                    "recorded"
                }
                _ => return Err(bad()),
            }
        };
        let rev = int(&r, "semantic_revision")?;
        let read = r["read_revision"].as_i64().unwrap_or(0);
        let mut extras = json!({});
        if purpose == "execution_summary" {
            extras["execution_summary"] = data["results"].clone();
        }
        // One subject can have several immutable historical batches. Their
        // original public subject and read revisions must not be combined.
        let batch = if matches!(purpose, "execution_summary" | "stage" | "milestone") {
            id
        } else {
            ""
        };
        db.execute("INSERT INTO zeek_hyper_notifications(id,objective_id,purpose,subject_id,state,
          semantic_revision,read_revision,published_at,sources_json,extras_json,publication) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
          params![id,goal,purpose,subject,state,rev,read,published,serde_json::to_string(&refs)?,extras.to_string(),batch])?;
        if read < rev && !matches!(state, "unavailable" | "resolved") {
            db.execute("INSERT INTO zeek_hyper_activity(token,conversation_id,objective_id,message_id,revision,changed_at)
                SELECT ?,conversation_id,id,?,?,? FROM zeek_hyper_objectives WHERE id=?",
                params![new_id("read"),id,rev,published,goal])?;
        }
        Ok(())
    })
}
