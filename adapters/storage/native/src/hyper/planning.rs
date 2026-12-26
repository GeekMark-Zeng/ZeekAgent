//! Bind proposals to user-authored source spans and catalog identities as one
//! transaction. No partially indexed plan can become dispatchable.
use super::*;
use std::collections::BTreeSet;
use zeekagent_coordination::{
    Assignment,
    directory::{candidates, choose},
};
use zeekagent_kernel::JobLease;

pub(super) fn record(
    db: &Connection,
    req: &Call,
    job: &JobLease,
    input: &Value,
    mut plan: Plan,
) -> Result<Value> {
    let goal = field(input, "objective_id")?;
    let input_id = field(input, "input_id")?;
    let current = objectives::get(db, goal)?;
    if current["input_revision"] != input["input_revision"]
        || current["review_required"] == true
        || current["intent"] == "stopped"
    {
        return Err(conflict("stale_plan"));
    }
    let revision = input["input_revision"]
        .as_u64()
        .ok_or_else(Error::unavailable)?;
    let (text, initial): (String, bool) = db.query_row(
        "SELECT text, issuer_kind='user' AND input_revision=1 AND json_extract(request_json,'$.text') IS text
            AND coalesce(json_array_length(request_json,'$.file_handoffs'),0)=0
            AND coalesce(json_extract(request_json,'$.legacy_file_rules'),0)=0
         FROM zeek_hyper_inputs WHERE id=? AND objective_id=? AND input_revision=?",
        params![input_id, goal, revision],
        |r| Ok((r.get(0)?, r.get(1)?)),
    )?;
    if initial {
        plan.bind_single_order(&text)
            .and_then(|()| plan.bind_local_checks(&text))
            .map_err(|e| invalid(&e.to_string()))?;
    }
    let allocation = zeekagent_coordination::synthesis::allocate(&plan, revision, &text)
        .map_err(|e| invalid(&e.to_string()))?;
    synthesis::record(db, goal, input_id, revision, &allocation)?;
    let rows = allocation.orders;
    let error = plan.authorize(&rows).err();
    let doc = serde_json::to_value(&plan)?;
    let receipt = json!({"input_revision":revision,"status":if error.is_none(){"proposed"}else{"blocked"},
        "job_id":job.job_id,"model_ref":job.payload["model_ref"],"responded_at":req.now,
        "plan":doc,"summary":plan.summary,"reason":error.as_ref().map(|e|e.to_string())});
    db.execute(
        "UPDATE zeek_hyper_inputs SET planning_json=? WHERE id=?",
        params![receipt.to_string(), input_id],
    )?;
    let chat = field(&current, "conversation_id")?;
    let topic = compact(&plan.summary, 80);
    db.execute("UPDATE zeek_hyper_conversations SET title=CASE WHEN
        (SELECT count(*) FROM zeek_hyper_objectives WHERE conversation_id=?1)=1 AND topic IS NULL THEN ?2 ELSE title END,
        topic=?2 WHERE id=?1",params![chat,topic])?;
    let catalog = directory::registered(db)?;
    if error.is_none() {
        for (i, work) in plan.proposals.iter().enumerate() {
            let key = work.workspace_reference.as_deref();
            let applicable = rows
                .iter()
                .filter(|a| a.participants.contains(&i))
                .map(|a| a.text.as_str())
                .collect::<Vec<_>>()
                .join("\n");
            let scoped = if plan.proposals.len() == 1 {
                &text
            } else {
                &applicable
            };
            let proposed = registration::candidate(db, input_id, key, plan.proposals.len() == 1)?;
            let mut matched = if let Some(ref current) = proposed {
                let canonical = field(&current["binding"], "path")?;
                catalog
                    .iter()
                    .find(|w| w.root_path == canonical)
                    .map(|w| (w, "path"))
            } else {
                choose(&catalog, key, scoped)
            };
            if proposed.is_none() && matched.is_none() && revision > 1 && plan.proposals.len() == 1
            {
                let existing = prior_workspace(db, goal)?;
                if let Some(item) = catalog.iter().find(|w| existing.as_ref() == Some(&w.id))
                    && key.is_none_or(|s| candidates(&catalog, s) == vec![item])
                {
                    matched = Some((item, "binding"));
                }
            }
            let lookup = if proposed.is_some() {
                matched.map(|(w, _)| vec![w]).unwrap_or_default()
            } else {
                key.map(|key| candidates(&catalog, key)).unwrap_or_default()
            };
            let selection = new_id("resolution");
            let state = if matched.is_some() {
                "registered"
            } else if lookup.is_empty() {
                "needs_reference"
            } else {
                "needs_choice"
            };
            let mut target = json!({"id":selection,"version":1,"objective_id":goal,"source_input_id":input_id,
                "input_revision":revision,"proposal_index":i,"outcome":work.outcome,"workspace_reference":key,
                "state":state,"candidates":lookup,"workspace":matched.map(|m|m.0),"basis":matched.map(|m|m.1),
                "work_item_id":null,"answer_text":null});
            let prior = revision > 1
                && matched.is_some()
                && followup::prior(db, goal, &target["workspace"])?.is_some();
            let selected = adoption::plan(db, &mut target, scoped, prior)?;
            db.execute("INSERT INTO zeek_hyper_targets(id,objective_id,input_id,proposal_index,detail_json)
                VALUES(?,?,?,?,?)",params![selection,goal,input_id,i,target.to_string()])?;
            if let Some(selected) = selected {
                adoption::reserve(db, &target, &selected, 1)?;
            }
            if let Some(data) = proposed {
                registration::attach(db, req, &target, data)?;
            }
            targets::notice(db, req, &target)?;
        }
        materialize(db, req, goal, input_id, &plan, &rows)?;
    }
    let v = objectives::changed(db, req, goal)?;
    conversations::activity(db, req, chat, Some(goal), &format!("reply-{input_id}"), v)?;
    Ok(doc)
}

fn prior_workspace(db: &Connection, goal: &str) -> Result<Option<String>> {
    Ok(db
        .prepare_cached(
            "SELECT min(workspace_id) FROM zeek_hyper_work_items
        WHERE objective_id=? AND management_state='managed' HAVING count(DISTINCT workspace_id)=1",
        )?
        .query_row([goal], |row| row.get(0))
        .optional()?)
}

fn distinct_inspections(
    db: &Connection,
    plan: &Plan,
    claims: &[Assignment],
    targets: &[Value],
    text: &str,
) -> Result<bool> {
    let available = directory::registered(db)?;
    let mut resolved = Vec::with_capacity(targets.len());
    for target in targets {
        let Some(workspace) = available
            .iter()
            .find(|item| target["workspace"]["id"] == item.id)
        else {
            return Ok(false);
        };
        if !matches!(target["basis"].as_str(), Some("path" | "id"))
            || target["existing_task_required"] == true
            || target["workspace"] != serde_json::to_value(workspace)?
        {
            return Ok(false);
        }
        resolved.push(workspace);
    }
    Ok(zeekagent_coordination::directory::separate_inspections(
        plan, text, claims, &resolved,
    ))
}

pub(super) fn materialize(
    db: &Connection,
    req: &Call,
    goal: &str,
    input: &str,
    plan: &Plan,
    claims: &[Assignment],
) -> Result<()> {
    plan.authorize(claims)
        .map_err(|e| invalid(&e.to_string()))?;
    let mut targets = for_input(db, input)?;
    if targets.len() != plan.proposals.len() {
        return Err(conflict("missing_target"));
    }
    if targets.iter().any(|item| item["state"] != "registered") {
        return Ok(());
    }
    if targets.iter().any(|item| item["work_item_id"].is_string()) {
        return Err(conflict("already_dispatched"));
    }
    let (raw,text,initial):(String,String,bool) = db.query_row(
        "SELECT request_json,text,issuer_kind='user' AND input_revision=1 FROM zeek_hyper_inputs WHERE id=? AND objective_id=?",
        [input, goal],
        |r| Ok((r.get(0)?,r.get(1)?,r.get(2)?)),
    )?;
    let request: Value = serde_json::from_str(&raw)?;
    let mut settings = if request["execution_settings"].is_object() {
        request["execution_settings"].clone()
    } else {
        json!({})
    };
    if db.prepare_cached("SELECT 1 FROM zeek_hyper_synthesis WHERE input_id=? AND json_extract(state_json,'$.readonly')=1")?.exists([input])?{
        settings["permission_level"]=json!("workspace_readonly");
    }
    let mut items = vec![];
    let mut chosen = BTreeSet::new();
    let distinct = targets
        .iter()
        .map(|t| field(&t["workspace"], "id"))
        .collect::<Result<Vec<_>>>()?
        .into_iter()
        .all(|id| chosen.insert(id));
    if !distinct
        && !(initial
            && request["execution_settings"]["permission_level"] == "workspace_readonly"
            && distinct_inspections(db, plan, claims, &targets, &text)?)
    {
        return Err(invalid("duplicate_workspace_assignment"));
    }
    let mut deliveries = vec![];
    let requirement_ids: Vec<_> = claims.iter().map(|_| new_id("requirement")).collect();
    let current = objectives::get(db, goal)?;
    let revision = current["input_revision"]
        .as_u64()
        .ok_or_else(Error::unavailable)?;
    for (index, target) in targets.iter_mut().enumerate() {
        let workspace = &target["workspace"];
        let wid = field(workspace, "id")?;
        let receiving = field(workspace, "name")?;
        let title = field(target, "outcome")?;
        let dependencies = plan
            .dependencies
            .iter()
            .filter(|e| e.downstream_index == index)
            .count();
        let assigned = claims
            .iter()
            .position(|a| a.owner == Some(index))
            .or_else(|| claims.iter().position(|a| a.participants.contains(&index)))
            .ok_or_else(Error::unavailable)?;
        let existing = if revision > 1 && plan.dependencies.is_empty() {
            followup::prior(db, goal, workspace)?
        } else {
            None
        };
        let is_followup = existing.is_some();
        let task = existing.unwrap_or_else(|| new_id("task"));
        let mut state = if dependencies == 0 {
            "ready"
        } else {
            "waiting_dependency"
        };
        if !is_followup {
            let source = claims
                .iter()
                .filter(|a| a.participants.contains(&index))
                .map(|a| a.text.as_str())
                .collect::<Vec<_>>()
                .join("\n");
            let ceiling = preferences::original(&settings, &source)?;
            let mut prefs = settings.clone();
            prefs["permission_level"] = json!(ceiling);
            let mut meta = json!({"workspace_name":receiving,"outcome":title,"settings_revision":1,"requested_settings":prefs,
            "permission_ceiling":ceiling,
            "control_epoch":1,"requirement_id":requirement_ids[assigned],"dependency_count":dependencies,
            "location_epoch":workspace["location_epoch"],"root_path":workspace["root_path"],
            "settings_source":"original_instruction","closure":"open","objective_control_epoch":current["control_epoch"]});
            if adoption::bind(db, &task, target, &mut meta)? {
                if dependencies != 0 {
                    return Err(conflict("adoption_requires_available_dependencies"));
                }
                state = "waiting_session";
            }
            db.execute("INSERT INTO zeek_hyper_work_items(id,objective_id,workspace_id,source_input_id,input_revision,
            proposal_index,version,state,management_state,intent,priority,created_at,ready_since,detail_json)
            VALUES(?1,?2,?3,?4,?5,?6,1,?7,'managed','active','normal',?8,?9,?10)",
            params![task,goal,wid,input,revision,index,state,req.now,(dependencies==0).then_some(&req.now),meta.to_string()])?;
        }
        items.push(
            json!({"task_id":task,"workspace_id":wid,"workspace_name":receiving,"outcome":title}),
        );
        deliveries.push(json!({"work_item_id":task,"workspace_id":wid,"workspace_name":receiving,"outcome":title,
            "session_id":null,"state":"pending"}));
        target["work_item_id"] = json!(task);
        db.execute(
            "UPDATE zeek_hyper_targets SET work_item_id=?,detail_json=? WHERE id=?",
            params![task, target.to_string(), field(target, "id")?],
        )?;
        if !is_followup {
            event(
                db,
                req,
                "hyper.dispatch.changed",
                json!({"objective_id":goal,"task_id":task,"state":state}),
            )?;
        }
    }
    // This input has not yet had a dispatch. Only its unassigned draft spans
    // can be replaced by the validated, exact quotation boundaries.
    db.execute(
        "DELETE FROM zeek_hyper_requirements WHERE source_input_id=? AND state='unassigned'",
        [input],
    )?;
    for (index, claim) in claims.iter().enumerate() {
        let owner = field(
            &items[claim.owner.ok_or_else(|| invalid("missing_owner"))?],
            "task_id",
        )?;
        let peers = claim
            .participants
            .iter()
            .map(|&i| &items[i])
            .collect::<Vec<_>>();
        let data = json!({"text":claim.text,"participants":peers,"separate_acceptance":claim.separate_acceptance});
        db.execute("INSERT INTO zeek_hyper_requirements(id,objective_id,input_revision,source_input_id,start,end,
            required,state,owner_task_id,detail_json) VALUES(?,?,?,?,?,?,1,'awaiting_evidence',?,?)",
            params![requirement_ids[index],goal,revision,input,claim.start,claim.end,owner,data.to_string()])?;
    }
    for edge in &plan.dependencies {
        db.execute("INSERT INTO zeek_hyper_dependencies(id,objective_id,upstream,downstream,required_result)
            VALUES(?,?,?,?,?)",params![new_id("edge"),goal,field(&items[edge.upstream_index],"task_id")?,
            field(&items[edge.downstream_index],"task_id")?,edge.required_result])?;
    }
    handoffs::attach(db, req, goal, input)?;
    db.execute(
        "UPDATE zeek_hyper_inputs SET delivery_json=json_set(delivery_json,'$.deliveries',json(?))
        WHERE id=?",
        params![serde_json::to_string(&deliveries)?, input],
    )?;
    if revision > 1 {
        for item in &items {
            followup::advance(db, req, field(item, "task_id")?)?;
        }
    }
    Ok(())
}

fn for_input(db: &Connection, input: &str) -> Result<Vec<Value>> {
    let raw = db
        .prepare_cached(
            "SELECT detail_json FROM zeek_hyper_targets WHERE input_id=? ORDER BY proposal_index",
        )?
        .query_map([input], |r| r.get::<_, String>(0))?
        .collect::<rusqlite::Result<Vec<_>>>()?;
    raw.iter().map(|s| Ok(serde_json::from_str(s)?)).collect()
}
