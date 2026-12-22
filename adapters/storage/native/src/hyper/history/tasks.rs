use super::*;
#[cfg(test)]
mod tests;

/// Historical HyperWorkspaceSummary omitted the initial location epoch.
/// Never fill a missing origin from today's workspace registration.
fn workspace_summary(value: &Value) -> Result<Value> {
    let mut item = decode(value)?;
    if !item.is_null() {
        let row = item.as_object_mut().ok_or_else(bad)?;
        if row
            .entry("location_epoch")
            .or_insert(json!(1))
            .as_i64()
            .is_none_or(|epoch| epoch <= 0)
        {
            return Err(bad());
        }
    }
    Ok(item)
}

fn link(db: &Connection, item: &Value, target: &Value) -> Result<()> {
    let task = field(item, "id")?;
    let goal = field(item, "objective_id")?;
    let source = field(target, "source_input_id")?;
    if item["objective_id"] != target["objective_id"]
        || item["workspace_id"] != target["workspace"]["id"]
    {
        return Err(bad());
    }
    let workspace = field(item, "workspace_id")?;
    let title = field(target, "outcome")?;
    let label = field(&target["workspace"], "name")?;
    let body = json!({"work_item_id":task,"workspace_id":workspace,"workspace_name":label,"outcome":title,
        "session_id":item["session_id"],"state":if item["management_state"]!="managed"||item["intent"]=="stopped"{
           "cancelled"}else if item["session_id"].is_string(){"delivered"}else{"held"}});
    if db.execute(
        "UPDATE zeek_hyper_inputs SET delivery_json=json_insert(
      delivery_json,'$.deliveries[#]',json(?)) WHERE id=? AND objective_id=?",
        params![body.to_string(), source, goal],
    )? != 1
    {
        return Err(bad());
    }
    Ok(())
}

fn restore_items(db: &Connection, unresolved: &mut BTreeSet<String>) -> Result<()> {
    let mut resolved = Index::new();
    crate::history::retained(db, "zeek_hyper_target_resolutions", |row| {
        if let Some(id) = row["work_item_id"].as_str() {
            let mut target = row.clone();
            target["workspace"] = workspace_summary(&row["workspace"])?;
            if resolved
                .get(id)
                .is_none_or(|r| r["input_revision"].as_i64() <= row["input_revision"].as_i64())
            {
                resolved.insert(id.to_owned(), target);
            }
        }
        Ok(())
    })?;
    let mut assignments = Index::new();
    crate::history::retained(db, "zeek_hyper_assignments", |row| {
        if row["status"] == "active"
            && assignments
                .insert(field(&row, "work_item_id")?.to_owned(), row)
                .is_some()
        {
            return Err(bad());
        }
        Ok(())
    })?;
    let mut ceilings = BTreeMap::new();
    crate::history::retained(db, "zeek_hyper_mandates", |row| {
        if row["status"] == "active"
            && let Some(task) = row["work_item_id"].as_str()
        {
            let cap = preferences::level(&row["permission_ceiling"])?;
            ceilings
                .entry(task.to_owned())
                .and_modify(|v: &mut zeekagent_security::PermissionLevel| *v = cap.min(*v))
                .or_insert(cap);
        }
        Ok(())
    })?;
    let mut original = BTreeMap::new();
    crate::history::retained(db, "zeek_hyper_plan_outcomes", |r| {
        original.insert(
            (
                field(&r, "objective_id")?.to_owned(),
                int(&r, "input_revision")?,
                int(&r, "proposal_index")?,
            ),
            field(&r, "requirement_id")?.to_owned(),
        );
        Ok(())
    })?;
    crate::history::retained(db, "zeek_hyper_work_items", |item| {
        let key = field(&item, "id")?;
        let goal = field(&item, "objective_id")?;
        let target = resolved.get(key).ok_or_else(bad)?;
        let workspace = field(&item, "workspace_id")?;
        let revision = int(target, "input_revision")?;
        let proposal = int(target, "proposal_index")?;
        link(db, &item, target)?;
        let data = &target["workspace"];
        let assignment = assignments.get(key).unwrap_or(&Value::Null);
        let run = assignment["run_id"].as_str();
        if let Some(id) = run
            && !db
                .prepare_cached(
                    "SELECT 1 FROM zeek_runs r JOIN zeek_sessions s ON r.session_id=s.id
                WHERE r.id=? AND s.id=? AND s.workspace_id=? AND r.generation>=?",
                )?
                .exists(params![
                    id,
                    item["session_id"].as_str(),
                    workspace,
                    int(assignment, "generation")?
                ])?
        {
            return Err(bad());
        }
        let prefs = decode(&item["execution_settings"])?;
        let ceiling = ceilings
            .get(key)
            .copied()
            .unwrap_or(zeekagent_security::PermissionLevel::WorkspaceReadonly);
        let task_state = if item["management_state"] != "managed" {
            "detached"
        } else if item["intent"] == "stopped" {
            "stopped"
        } else if run.is_some() {
            "dispatched"
        } else {
            "review_required"
        };
        let current = objectives::get(db, goal)?;
        let requirement = original
            .get(&(goal.to_owned(), revision, proposal))
            .map(String::as_str)
            .unwrap_or(key);
        let mut details = json!({"legacy":true,"workspace_name":data["name"],"outcome":target["outcome"],
            "root_path":data["root_path"],"location_epoch":data["location_epoch"],
            "settings_revision":item["settings_revision"],"requested_settings":prefs,
            "settings_source":if int(&item,"settings_revision")?>1{"work_item"}else{"original_instruction"},
            "permission_ceiling":ceiling,"control_epoch":item["control_epoch"],
            "objective_control_epoch":current["control_epoch"],"requirement_id":requirement,
            "dependency_count":0,"closure":item["closure"]});
        if let Some(run) = run {
            let raw: Option<String> = db
                .prepare_cached(
                    "SELECT json_extract(snapshot_json,'$.phases[#-1].details.delivery')
                 FROM zeek_runs WHERE id=? AND status='succeeded'",
                )?
                .query_row([run], |r| r.get(0))
                .optional()?
                .flatten();
            if let Some(raw) = raw {
                let original: Value = serde_json::from_str(&raw)?;
                let msg = original["final_message_id"]
                    .as_str()
                    .or_else(|| original["message_id"].as_str());
                if let Some(m)=msg && let Some((version,hash))=db.prepare_cached(
                    "SELECT m.version,m.content_digest FROM zeek_messages m JOIN zeek_runs r
                    ON r.turn_id=m.turn_id AND m.owner_session_id=r.session_id
                    WHERE r.id=? AND m.id=? AND m.role='assistant' AND m.status='completed'")?
                    .query_row([run,m],|row|Ok((row.get::<_,i64>(0)?,row.get::<_,String>(1)?))).optional()?{
                    if original["final_message_version"]!=version || original["final_message_digest"]!=hash {
                        return Err(bad())
                    }
                    let mut receipt=copy(&original,&["user_ended","verification_status"]);
                    receipt["file_count"]=json!(original["files"].as_array().ok_or_else(bad)?.len());
                    receipt["message_id"]=json!(m);
                    receipt["message_version"]=json!(version);
                    receipt["message_digest"]=json!(hash);
                    details["delivery"]=receipt;
                }
            }
        }
        if run.is_none()
            && current["closure"] == "completed"
            && item["management_state"] == "managed"
        {
            unresolved.insert("missing_coordinated_delivery".into());
        }
        db.execute("INSERT INTO zeek_hyper_work_items(id,objective_id,workspace_id,source_input_id,input_revision,
          proposal_index,version,state,management_state,intent,priority,created_at,ready_since,session_id,
          development_id,run_id,detail_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
          params![key,goal,workspace,field(target,"source_input_id")?,revision,proposal,
          int(&item,"version")?,task_state,field(&item,"management_state")?,field(&item,"intent")?,
          if int(&item,"priority")?>0{"urgent"}else{"normal"},field(&item,"created_at")?,item["ready_since"].as_str(),item["session_id"].as_str(),
          item["development_id"].as_str(),run,details.to_string()])?;
        Ok(())
    })
}

fn targets(db: &Connection) -> Result<()> {
    crate::history::retained(db, "zeek_hyper_target_resolutions", |r| {
        let mut item = copy(
            &r,
            &[
                "id",
                "version",
                "objective_id",
                "source_input_id",
                "input_revision",
                "proposal_index",
                "outcome",
                "workspace_reference",
                "state",
                "basis",
                "work_item_id",
                "answer_text",
            ],
        );
        item["candidates"] = decode(&r["candidates"])?;
        item["workspace"] = workspace_summary(&r["workspace"])?;
        db.execute("INSERT INTO zeek_hyper_targets(id,objective_id,input_id,proposal_index,work_item_id,detail_json)
          VALUES(?,?,?,?,?,?)",params![field(&r,"id")?,field(&r,"objective_id")?,field(&r,"source_input_id")?,
             int(&r,"proposal_index")?,r["work_item_id"].as_str(),item.to_string()])?;
        Ok(())
    })
}

fn instructions(db: &Connection) -> Result<()> {
    // Resolve only the actual coordinator-linked message in its owning run.
    // A summary, a task title or a later user follow-up is not an instruction.
    db.execute("INSERT INTO zeek_hyper_instructions(id,objective_id,work_item_id,input_id,session_id,
      run_id,message_id,message_version,message_digest,mandate_json,created_at)
      SELECT 'archived-'||m.id,t.objective_id,t.id,u.id,r.session_id,r.id,m.id,m.version,m.content_digest,
             json_object('archived',json('true')),m.created_at
      FROM zeek_hyper_work_items t JOIN zeek_runs r ON r.session_id=t.session_id
      JOIN zeek_turns a ON a.id=r.turn_id AND a.effective_run_id=r.id
      JOIN zeek_messages m ON m.turn_id=r.turn_id AND m.owner_session_id=r.session_id
      JOIN zeek_hyper_inputs u ON u.objective_id=t.objective_id AND u.id=json_extract(m.source_ids,'$[0]')
      WHERE m.role='user' AND m.status='completed' AND t.management_state<>'source_retired'
       AND json_array_length(m.source_ids)=1 AND json_extract(r.snapshot_json,'$.development_id')=t.development_id
      ORDER BY m.created_at,m.id",[])?;
    Ok(())
}

fn reports(db: &Connection) -> Result<()> {
    let claims = index(db, "zeek_workspace_purpose_claims", "report_id")?;
    crate::history::retained(db, "zeek_hyper_workspace_reports", |r| {
        let id = field(&r, "id")?;
        let goal = field(&r, "objective_id")?;
        let task = field(&r, "work_item_id")?;
        let run = field(&r, "run_id")?;
        let generation = int(&r, "generation")?;
        let location:Option<(String,String,String)>=db.prepare_cached(
            "SELECT t.workspace_id,w.display_name,r.session_id FROM zeek_hyper_work_items t
            JOIN zeek_runs r ON r.session_id=t.session_id JOIN zeek_workspaces w ON w.id=t.workspace_id
            WHERE t.id=? AND t.objective_id=? AND r.id=? AND r.generation>=?")?
            .query_row(params![task,goal,run,generation],|x|Ok((x.get(0)?,x.get(1)?,x.get(2)?))).optional()?;
        let Some((workspace, name, session)) = location else {
            if db.prepare_cached("SELECT 1 FROM zeek_hyper_work_items WHERE id=? AND management_state='source_retired'")?
            .exists([task])?{return Ok(())}
            return Err(bad());
        };
        let mut doc = copy(
            &r,
            &[
                "id",
                "kind",
                "version",
                "run_id",
                "generation",
                "created_at",
                "summary",
                "review_id",
            ],
        );
        doc["digest"] = r["content_digest"].clone();
        doc["task_id"] = json!(task);
        doc["workspace_id"] = json!(workspace);
        doc["workspace_name"] = json!(name);
        doc["session_id"] = json!(session);
        if let Some(claim) = claims.get(id) {
            doc["workspace_purpose"] = claim["description"].clone()
        }
        db.execute("INSERT INTO zeek_hyper_workspace_reports(id,objective_id,work_item_id,run_id,generation,
            kind,summary,detail_json,logical_key) VALUES(?,?,?,?,?,?,?,?,?)",
            params![id,goal,task,run,generation,field(&r,"kind")?,field(&r,"summary")?,
                doc.to_string(),field(&r,"logical_key")?])?;
        Ok(())
    })
}

pub(super) fn restore(db: &Connection, blockers: &mut BTreeSet<String>) -> Result<()> {
    restore_items(db, blockers).map_err(phase("history_hyper_tasks"))?;
    targets(db)?;
    instructions(db)?;
    reports(db)?;
    crate::history::retained(db, "zeek_hyper_dependencies", |e| {
        db.execute("INSERT INTO zeek_hyper_dependencies(id,objective_id,upstream,downstream,required_result)
            VALUES(?,?,?,?,?)",params![field(&e,"id")?,field(&e,"objective_id")?,field(&e,"upstream_id")?,
                field(&e,"downstream_id")?,field(&e,"required_result")?])?;
        Ok(())
    })?;
    db.execute("UPDATE zeek_hyper_work_items AS t SET detail_json=json_set(detail_json,
        '$.dependency_count',(SELECT count(*) FROM zeek_hyper_dependencies d WHERE d.downstream=t.id))",[])?;
    Ok(())
}
