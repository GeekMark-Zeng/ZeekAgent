//! A delivery is an immutable receipt. Its present applicability is a read
//! projection: losing one workspace never erases another workspace's result.
use super::*;
use std::collections::{BTreeMap, BTreeSet};

struct Sources<'a> {
    db: &'a Connection,
    goal: &'a str,
    native: BTreeMap<String, (String, Value)>,
}

impl<'a> Sources<'a> {
    fn new(db: &'a Connection, goal: &'a str) -> Self {
        Self {
            db,
            goal,
            native: BTreeMap::new(),
        }
    }

    fn participant(
        &mut self,
        id: &str,
        member: &Value,
        proof: &Value,
        output: Option<&Value>,
    ) -> Result<bool> {
        if proof["task_id"] != member["task_id"] || !proof["task_id"].is_string() {
            return Ok(false);
        }
        let task = field(proof, "task_id")?;
        let run = field(proof, "run_id")?;
        let reply = output.map(|v| &v["reply"]);
        if let Some(reply) = reply
            && (reply["task_id"] != task
                || reply["run_id"] != run
                || reply["workspace_id"] != member["workspace_id"]
                || reply["session_id"] != proof["session_id"]
                || reply["generation"] != proof["generation"])
        {
            return Ok(false);
        }
        // Imported proofs passed historical manifest, citation and phase checks.
        // They have no native F decision and cannot be upgraded into a live grant.
        let prior = output.is_none_or(|item| item["state"] == "local_verified")
            && acceptance::preserved(self.db, task, id, run, proof)?;
        let legacy:Option<bool>=self.db.prepare_cached(
            "SELECT coalesce(json_extract(t.detail_json,'$.legacy'),0)
             FROM zeek_hyper_work_items t
             JOIN zeek_workspaces w ON w.id=t.workspace_id AND w.archived_at IS NULL AND w.deleted_at IS NULL
               AND w.location_epoch=json_extract(t.detail_json,'$.location_epoch')
             JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=w.id
               AND s.archived_at IS NULL AND s.deleted_at IS NULL
             JOIN zeek_runs r ON r.id=?5 AND (r.id=t.run_id OR ?12)
               AND r.session_id=s.id AND r.status='succeeded'
             JOIN zeek_turns b ON b.id=r.turn_id AND b.effective_run_id=r.id
             JOIN zeek_messages m ON m.turn_id=r.turn_id AND m.owner_session_id=s.id
               AND m.role='assistant' AND m.status='completed'
             JOIN zeek_session_messages l ON l.message_id=m.id AND l.session_id=s.id
               AND (l.frozen_version IS NULL OR l.frozen_version=m.version)
             JOIN zeek_copy_snapshot_cursors c ON c.working_copy_id=s.working_copy_id
               AND c.effect_epoch=c.snapshot_epoch
             JOIN zeek_snapshots a ON a.workspace_id=w.id
             WHERE t.objective_id=?1 AND t.id=?2 AND t.management_state='managed' AND t.intent<>'stopped'
               AND w.id=?3 AND s.id=?4 AND r.generation=?6 AND m.id=?7 AND m.version=?8
               AND m.content_digest=?9 AND a.id=?10 AND json_extract(a.snapshot_json,'$.manifest.digest')=?11
               AND (a.id=c.snapshot_id OR ?12 OR (coalesce(json_extract(t.detail_json,'$.legacy'),0)=0 AND EXISTS(
                   SELECT 1 FROM zeek_capture_links original
                   JOIN zeek_capture_links fresh ON fresh.owner_digest=original.owner_digest
                       AND fresh.working_copy_id=original.working_copy_id AND fresh.stage='current'
                       AND fresh.run_id=original.run_id AND fresh.generation=original.generation
                   JOIN zeek_snapshots live ON live.id=fresh.snapshot_id AND live.workspace_id=w.id
                   WHERE original.snapshot_id=a.id AND original.stage='current' AND original.run_id=r.id
                       AND original.generation=r.generation AND original.working_copy_id=s.working_copy_id
                       AND fresh.snapshot_id=c.snapshot_id
                       AND json_extract(a.snapshot_json,'$.manifest')=json_extract(live.snapshot_json,'$.manifest')
                       AND json_extract(a.snapshot_json,'$.root_identity')=json_extract(live.snapshot_json,'$.root_identity')
                       AND NOT EXISTS(SELECT 1 FROM zeek_candidate_inputs x
                           WHERE x.snapshot_id IN (a.id,c.snapshot_id))
               )))"
        )?.query_row(params![self.goal,task,member["workspace_id"].as_str(),proof["session_id"].as_str(),run,
             proof["generation"].as_i64(),proof["message_id"].as_str(),proof["message_version"].as_i64(),
             proof["message_digest"].as_str(),proof["snapshot_id"].as_str(),proof["snapshot_digest"].as_str(),prior],
             |row|row.get(0)).optional()?;
        let Some(legacy) = legacy else {
            return Ok(false);
        };
        if legacy {
            return Ok(reply.is_none_or(|r| {
                r["kind"] == "delivery"
                    && r["id"] == proof["message_id"]
                    && r["version"] == proof["message_version"]
                    && r["digest"] == proof["message_digest"]
            }));
        }
        let entry:Option<(String,String)>=self.db.prepare_cached(
            "SELECT c.receipt,p.detail_json FROM zeek_hyper_local_checks c
             JOIN zeek_run_dispositions d ON d.run_id=c.run_id AND d.decision='verified'
               AND d.source_id=json_extract(c.receipt,'$.source')
               AND json_extract(d.details_json,'$.final_message_id')=json_extract(c.receipt,'$.evidence.message_id')
             JOIN zeek_hyper_workspace_reports p ON p.id=json_extract(c.receipt,'$.reply.id')
               AND p.run_id=c.run_id AND p.work_item_id=c.work_item_id AND p.kind='delivery'
               AND p.generation=d.generation AND p.objective_id=?
             WHERE c.requirement_id=? AND c.work_item_id=? AND c.run_id=? AND d.generation=?"
        )?.query_row(params![self.goal,id,task,run,proof["generation"].as_i64()],|r|Ok((r.get(0)?,r.get(1)?))).optional()?;
        let Some((raw, record)) = entry else {
            return Ok(false);
        };
        let receipt: Value = serde_json::from_str(&raw)?;
        let report: Value = serde_json::from_str(&record)?;
        let mut normalized = proof.clone();
        if let Some(obj) = normalized.as_object_mut() {
            obj.remove("workspace_id");
            obj.remove("workspace_name");
        }
        if normalized != receipt["evidence"]
            || receipt["reply"] != reports::reference(&report)
            || report["digest"] != proof["summary_digest"]
            || output.is_some_and(|item| {
                item["reply"] != receipt["reply"]
                    || item["verification_summary"] != receipt["verification_summary"]
            })
        {
            return Ok(false);
        }
        let version = field(&receipt, "source")?;
        if !self.native.contains_key(run) {
            if !handoffs::consumed(self.db, self.goal, Some(task))? {
                return Ok(false);
            }
            let doc = match crate::verification::passed_document(self.db, run, version) {
                Ok(doc) => doc,
                Err(e) if e.status < 500 => return Ok(false),
                Err(e) => return Err(e),
            };
            self.native.insert(run.into(), (version.into(), doc));
        }
        let (source, doc) = &self.native[run];
        Ok(source == version
            && doc["snapshot_id"] == proof["snapshot_id"]
            && doc["snapshot_digest"] == proof["snapshot_digest"])
    }

    fn bound(&mut self, id: &str, state: &str, item: Option<&Value>) -> Result<bool> {
        let raw: Option<(String, String)> = self
            .db
            .prepare_cached(
                "SELECT h.owner_task_id,h.detail_json FROM zeek_hyper_requirements h
             JOIN zeek_hyper_inputs i ON i.id=h.source_input_id AND i.objective_id=h.objective_id
               AND i.input_revision=h.input_revision
             WHERE h.id=? AND h.objective_id=? AND h.state=? AND h.owner_task_id IS NOT NULL
               AND h.start>=0 AND h.end>h.start AND h.end<=length(i.text)
               AND substr(i.text,h.start+1,h.end-h.start)=json_extract(h.detail_json,'$.text')",
            )?
            .query_row(params![id, self.goal, state], |r| {
                Ok((r.get(0)?, r.get(1)?))
            })
            .optional()?;
        let Some((owner, raw)) = raw else {
            return Ok(false);
        };
        let doc: Value = serde_json::from_str(&raw)?;
        let proof = &doc["evidence"];
        if let Some(row) = item
            && (row["requirement"] != doc["text"]
                || row["peer_evidence"] != doc["peer_evidence"]
                || ["check", "snapshot_digest", "process_ids"]
                    .iter()
                    .any(|key| row[key] != proof[key]))
        {
            return Ok(false);
        }
        let Some(members) = doc["participants"].as_array() else {
            return Ok(false);
        };
        let Some(primary) = members.iter().find(|p| p["task_id"] == owner) else {
            return Ok(false);
        };
        if !self.participant(id, primary, proof, item)? {
            return Ok(false);
        }
        if state == "joint_verified" {
            return match handoffs::covered(self.db, id, &owner, &doc, proof) {
                Ok(Some(witness)) => Ok(proof["joint"] == witness
                    && item.is_none_or(|r| {
                        r["joint_check"] == witness["check"]
                            && r["file_version"]["handoff_id"] == witness["source"]["handoff_id"]
                    })),
                Ok(None) => Ok(false),
                Err(e) if e.status < 500 => Ok(false),
                Err(e) => Err(e),
            };
        }
        let peers = doc["peer_evidence"]
            .as_array()
            .map(Vec::as_slice)
            .unwrap_or_default();
        if peers.len() + 1 != members.len()
            || !peers.is_empty() && doc["separate_acceptance"] != true
        {
            return Ok(false);
        }
        let mut seen = BTreeSet::from([owner.as_str()]);
        for peer in peers {
            let Some(member) = members.iter().find(|p| p["task_id"] == peer["task_id"]) else {
                return Ok(false);
            };
            if !seen.insert(field(peer, "task_id")?)
                || member["workspace_id"] != peer["workspace_id"]
                || !self.participant(id, member, peer, None)?
            {
                return Ok(false);
            }
        }
        Ok(true)
    }
}

pub(super) fn requirements(db: &Connection, goal: &str, items: &mut [Value]) -> Result<()> {
    let mut sources = Sources::new(db, goal);
    for item in items {
        let expired = match item["state"].as_str() {
            Some("evidence_stale") => true,
            Some(state @ ("local_verified" | "joint_verified")) => {
                !sources.bound(field(item, "id")?, state, None)?
            }
            _ => false,
        };
        if expired {
            item["state"] = json!("evidence_stale");
            let obj = item.as_object_mut().ok_or_else(Error::unavailable)?;
            for name in ["evidence", "peer_evidence", "last_joint_attempt"] {
                obj.remove(name);
            }
        }
    }
    Ok(())
}

/// Both archived and native decisions cite the exact numbered result passages.
/// The summary is claim 1 and each next step consumes one more claim number.
/// User instructions and decision claims have independent cardinalities.
pub(super) fn supports(
    db: &Connection,
    goal: &str,
    prior: &Value,
    results: &[Value],
) -> Result<bool> {
    let Some(summary) = prior["summary"].as_str() else {
        return Ok(false);
    };
    if prior["status"] != "verified" || summary.trim().is_empty() {
        return Ok(false);
    }
    let steps = match prior.get("next_steps") {
        None => 0,
        Some(Value::Array(values))
            if values
                .iter()
                .all(|v| v.as_str().is_some_and(|s| !s.trim().is_empty())) =>
        {
            values.len()
        }
        _ => return Ok(false),
    };
    let mut requested = Vec::new();
    let mut subjects = BTreeMap::new();
    for item in results {
        match item["state"].as_str() {
            Some("review_required" | "coordinator_verified") => {
                if item["state"] == "coordinator_verified" && item["synthesis"] != *prior {
                    return Ok(false);
                }
                requested.push(&item["requirement"]);
            }
            Some("local_verified" | "joint_verified") => {
                let members = std::iter::once(&item["reply"])
                    .chain(item["peer_evidence"].as_array().into_iter().flatten());
                for member in members {
                    let Some(task) = member["task_id"].as_str() else {
                        return Ok(false);
                    };
                    if let Some(other) = subjects.insert(task, member)
                        && !same_source(other, member)
                    {
                        return Ok(false);
                    }
                }
            }
            _ if item["required"] == false => {}
            _ => return Ok(false),
        }
    }
    if requested.is_empty() || prior["requirements"] != json!(requested) || subjects.is_empty() {
        return Ok(false);
    }
    let Some(citations) = prior["citations"].as_array() else {
        return Ok(false);
    };
    // A factual batch attaches each versioned result verbatim
    // to one deterministic finding. Partial passages cannot replace it.
    let rollup = summary == synthesis::factual_summary(subjects.len());
    if rollup
        && (subjects.len() < 2
            || requested.len() != 1
            || citations.len() != subjects.len()
            || steps != 0)
    {
        return Ok(false);
    }
    let mut seen = BTreeMap::new();
    let mut covered = BTreeSet::new();
    let mut reports = BTreeMap::new();
    for citation in citations {
        let source = &citation["source"];
        let (Some(task), Some(id), Some(quote)) = (
            source["task_id"].as_str(),
            source["id"].as_str(),
            citation["quote"].as_str(),
        ) else {
            return Ok(false);
        };
        if source["kind"] != "result"
            || !subjects
                .get(task)
                .is_some_and(|key| same_source(key, source))
            || seen.insert(task, id).is_some_and(|prior| prior != id)
        {
            return Ok(false);
        }
        if !reports.contains_key(id) {
            let Some(raw) = db
                .prepare_cached(
                    "SELECT detail_json FROM zeek_hyper_workspace_reports
                   WHERE id=? AND objective_id=? AND work_item_id=? AND run_id=?",
                )?
                .query_row(params![id, goal, task, source["run_id"].as_str()], |r| {
                    r.get::<_, String>(0)
                })
                .optional()?
            else {
                return Ok(false);
            };
            let row: Value = serde_json::from_str(&raw)?;
            let Some(note) = row["summary"].as_str() else {
                return Ok(false);
            };
            let passages = if rollup {
                BTreeSet::from([note.to_owned()])
            } else {
                zeekagent_coordination::synthesis::passages(note)
                    .into_iter()
                    .collect()
            };
            reports.insert(id, (reports::reference(&row), passages));
        }
        let (reference, passages) = &reports[id];
        if source != reference || quote.trim().is_empty() || !passages.contains(quote) {
            return Ok(false);
        }
        let Some(numbers) = citation["claim_numbers"]
            .as_array()
            .filter(|v| !v.is_empty())
        else {
            return Ok(false);
        };
        if rollup && numbers.len() != 1 {
            return Ok(false);
        }
        for n in numbers {
            let Some(value) = n
                .as_u64()
                .filter(|num| *num > 0 && *num <= steps as u64 + 1)
            else {
                return Ok(false);
            };
            covered.insert(value);
        }
    }
    Ok(covered.len() == steps + 1 && seen.len() == subjects.len())
}

fn same_source(expected: &Value, source: &Value) -> bool {
    [
        "task_id",
        "session_id",
        "run_id",
        "workspace_id",
        "generation",
    ]
    .iter()
    .all(|k| !expected[k].is_null() && expected[k] == source[k])
}

pub(super) fn current(db: &Connection, goal: &str, outcomes: &mut [Value]) -> Result<bool> {
    let mut sources = Sources::new(db, goal);
    let mut local = false;
    let mut valid = true;
    for item in outcomes.iter_mut() {
        match item["state"].as_str() {
            Some(state @ ("local_verified" | "joint_verified")) => {
                if sources.bound(field(item, "id")?, state, Some(item))? {
                    local = true;
                } else {
                    *item = copy(item, &["id", "requirement", "required"]);
                    item["state"] = json!("evidence_stale");
                    valid &= item["required"] == false;
                }
            }
            Some("coordinator_verified") => {}
            Some("optional_not_delivered") if item["required"] == false => {}
            _ => valid &= item["required"] == false,
        }
    }
    valid &= local;
    if let Some(item) = outcomes
        .iter()
        .find(|v| v["state"] == "coordinator_verified")
    {
        valid = valid && supports(db, goal, &item["synthesis"], outcomes)?;
    }
    for item in outcomes
        .iter_mut()
        .filter(|v| v["state"] == "coordinator_verified")
    {
        if !valid || item["synthesis"]["status"] != "verified" {
            *item = copy(item, &["id", "requirement", "required"]);
            item["state"] = json!("review_required");
            valid = false;
        }
    }
    Ok(valid)
}

/// A prior local reply is still navigable after an explicit retry of the
/// same instruction. It must never supply evidence to a new run or survive
/// retirement of its workspace, report, message, session or delegation.
fn retry_reply(db: &Connection, goal: &str, item: &Value, link: &Value) -> Result<bool> {
    let Some(id) = link["id"].as_str().filter(|_| link["kind"] == "delivery") else {
        return Ok(false);
    };
    let source: Option<(String, String, String)> = db.prepare_cached(
        "WITH RECURSIVE chain(id) AS (
           SELECT run_id FROM zeek_hyper_work_items WHERE id=?1 AND objective_id=?2
           UNION
           SELECT json_extract(r.snapshot_json,'$.retry_of_run_id')
           FROM chain x JOIN zeek_runs r ON r.id=x.id
           WHERE r.session_id=?3 AND json_extract(r.snapshot_json,'$.execution_limit.work_item_id')=?1
             AND json_type(r.snapshot_json,'$.retry_of_run_id')='text'
         )
         SELECT p.detail_json,m.content_json,m.content_digest
         FROM zeek_hyper_workspace_reports p
         JOIN zeek_hyper_work_items t ON t.id=p.work_item_id AND t.objective_id=p.objective_id
           AND t.management_state='managed' AND t.intent<>'stopped' AND t.run_id<>p.run_id
         JOIN zeek_hyper_requirements h ON h.objective_id=t.objective_id AND h.owner_task_id=t.id AND h.id=?4
           AND json_extract(h.detail_json,'$.text')=?5
         JOIN zeek_workspaces w ON w.id=t.workspace_id AND w.archived_at IS NULL AND w.deleted_at IS NULL
           AND w.location_epoch=json_extract(t.detail_json,'$.location_epoch')
         JOIN zeek_sessions s ON s.id=t.session_id AND s.workspace_id=w.id
           AND s.archived_at IS NULL AND s.deleted_at IS NULL
         JOIN zeek_runs r ON r.id=p.run_id AND r.generation=p.generation AND r.session_id=s.id
           AND r.status='succeeded' AND r.id IN (SELECT id FROM chain)
         JOIN zeek_turns b ON b.id=r.turn_id AND b.session_id=s.id AND b.effective_run_id=t.run_id
         JOIN zeek_runs live ON live.id=t.run_id AND live.session_id=s.id AND live.turn_id=b.id
         JOIN zeek_config_snapshots cfg ON cfg.id=r.config_snapshot_id
           AND json_extract(cfg.snapshot_json,'$.mandate.task_id')=t.id
           AND json_extract(cfg.snapshot_json,'$.mandate.objective_id')=t.objective_id
           AND json_extract(cfg.snapshot_json,'$.development_id')=t.development_id
         JOIN zeek_config_snapshots fresh ON fresh.id=live.config_snapshot_id
           AND json_extract(fresh.snapshot_json,'$.mandate')=json_extract(cfg.snapshot_json,'$.mandate')
         JOIN zeek_run_dispositions d ON d.run_id=r.id AND d.generation=r.generation AND d.decision='verified'
           AND d.config_digest=json_extract(r.snapshot_json,'$.config_digest')
         JOIN zeek_messages m ON m.id=json_extract(d.details_json,'$.final_message_id')
           AND m.turn_id=b.id AND m.owner_session_id=s.id AND m.role='assistant' AND m.status='completed'
         JOIN zeek_session_messages l ON l.message_id=m.id AND l.session_id=s.id
           AND (l.frozen_version IS NULL OR l.frozen_version=m.version)
         WHERE p.id=?6 AND p.objective_id=?2 AND p.work_item_id=?1 AND p.kind='delivery'
           AND s.id=?3 AND w.id=?7 AND p.run_id=?8 AND p.generation=?9",
    )?.query_row(params![link["task_id"].as_str(), goal, link["session_id"].as_str(),
        item["id"].as_str(), item["requirement"].as_str(), id, link["workspace_id"].as_str(),
        link["run_id"].as_str(),link["generation"].as_i64()],
        |row|Ok((row.get(0)?,row.get(1)?,row.get(2)?))).optional()?;
    let Some((raw, message, fingerprint)) = source else {
        return Ok(false);
    };
    let report: Value = serde_json::from_str(&raw)?;
    let text = tasks::text(&message)?;
    Ok(reports::reference(&report) == *link
        && report["summary"] == text.trim()
        && crate::conversations::digest(&serde_json::from_str(&message)?)? == fingerprint
        && crate::conversations::digest(&json!([
            link["task_id"],
            link["run_id"],
            link["generation"],
            "delivery",
            text.trim(),
            null
        ]))? == link["digest"])
}

/// Only the historical display route can retain navigation to a superseded
/// local answer. The validity projection and every decision use current().
pub(super) fn visible_outcomes(db: &Connection, goal: &str, items: &mut [Value]) -> Result<()> {
    let references = items
        .iter()
        .enumerate()
        .filter(|(_, item)| {
            item["state"] == "local_verified"
                && item["peer_evidence"].as_array().is_none_or(Vec::is_empty)
                && item["reply"].is_object()
        })
        .map(|(n, item)| (n, item["reply"].clone()))
        .collect::<Vec<_>>();
    current(db, goal, items)?;
    for (n, link) in references {
        if items[n]["state"] == "evidence_stale" && retry_reply(db, goal, &items[n], &link)? {
            items[n]["reply"] = link;
        }
    }
    Ok(())
}

pub(super) fn available(db: &Connection, goal: &str, id: &str) -> Result<bool> {
    let Some(raw) = db
        .prepare_cached(
            "SELECT results_json FROM zeek_hyper_deliveries WHERE id=? AND objective_id=?",
        )?
        .query_row([id, goal], |r| r.get::<_, String>(0))
        .optional()?
    else {
        return Ok(false);
    };
    current(db, goal, &mut serde_json::from_str::<Vec<Value>>(&raw)?)
}

/// A workspace lifecycle change updates message visibility and SSE atomically.
/// Never republish an already seen result or synthesize a new reply on restore.
pub(super) fn refresh(db: &Connection, req: &Call, goal: &str) -> Result<()> {
    let mut select=db.prepare_cached(
        "SELECT n.id,d.id,n.state,d.results_json FROM zeek_hyper_notifications n
         JOIN zeek_hyper_deliveries d ON d.objective_id=n.objective_id AND (n.subject_id=d.id OR n.id=d.id)
         WHERE n.objective_id=? AND n.purpose='final' AND n.state IN ('recorded','unavailable')"
    )?;
    let mut rows = select.query([goal])?;
    let mut changed = Vec::new();
    while let Some(row) = rows.next()? {
        let raw: String = row.get(3)?;
        let active = current(db, goal, &mut serde_json::from_str::<Vec<Value>>(&raw)?)?;
        let state = if active { "recorded" } else { "unavailable" };
        if row.get::<_, String>(2)? != state {
            changed.push((row.get::<_, String>(0)?, row.get::<_, String>(1)?, state));
        }
    }
    drop(rows);
    for (id, delivery, state) in changed {
        let revision: i64 = db.query_row(
            "UPDATE zeek_hyper_notifications
             SET state=?,semantic_revision=semantic_revision+1,read_revision=semantic_revision+1
             WHERE id=? RETURNING semantic_revision",
            params![state, id],
            |r| r.get(0),
        )?;
        db.execute(
            "UPDATE zeek_hyper_activity SET seen=1 WHERE objective_id=? AND message_id=?",
            params![goal, id],
        )?;
        event(
            db,
            req,
            "hyper.notification.changed",
            json!({"notification_id":id,"objective_id":goal,
            "purpose":"final","state":state,"subject_id":delivery,"semantic_revision":revision,"read_revision":revision}),
        )?;
    }
    Ok(())
}

pub(crate) fn source_changed(db: &Connection, req: &Call, workspace: bool, id: &str) -> Result<()> {
    let related=db.prepare_cached(
        "SELECT t.objective_id,c.id,t.id FROM zeek_hyper_work_items t
           JOIN zeek_hyper_objectives g ON g.id=t.objective_id
           JOIN zeek_hyper_conversations c ON c.id=g.conversation_id AND c.deleted_at IS NULL
         WHERE t.management_state='managed' AND ((?1 AND t.workspace_id=?2) OR (NOT ?1 AND t.session_id=?2))"
    )?.query_map(params![workspace,id],|r|Ok((r.get::<_,String>(0)?,r.get::<_,String>(1)?,r.get::<_,String>(2)?)))?
      .collect::<rusqlite::Result<Vec<_>>>()?;
    let mut goals = BTreeSet::new();
    let mut chats = BTreeSet::new();
    for (goal, chat, task) in related {
        if goals.insert(goal.clone()) {
            refresh(db, req, &goal)?;
            objectives::changed(db, req, &goal)?;
        }
        if chats.insert(chat.clone()) {
            conversations::changed(db, req, &chat)?;
        }
        event(
            db,
            req,
            "hyper.task.changed",
            json!({"objective_id":goal,"task_id":task}),
        )?;
    }
    Ok(())
}
