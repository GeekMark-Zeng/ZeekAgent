//! The publisher, consumer and relative path always come from one original
//! user designation. The model can only select a concrete pending edit.
use super::*;

#[derive(Serialize)]
pub(super) struct OptionRow {
    pub(super) prompt: Value,
    pub(super) rule: String,
    pub(super) version: i64,
    supplier: String,
    recipient: String,
    previous: Option<String>,
    replaced: Option<String>,
    retained: Option<String>,
    purpose: String,
}

impl OptionRow {
    pub(super) fn involves(&self, id: &str) -> bool {
        self.supplier == id || self.recipient == id || self.previous.as_deref() == Some(id)
    }
}

struct Edge {
    id: String,
    from: String,
    to: String,
    result: String,
    pending: bool,
}

fn graph(db: &Connection, goal: &str) -> Result<Vec<Edge>> {
    Ok(db
        .prepare_cached(
            "SELECT e.id,e.upstream,e.downstream,e.required_result,
             e.evidence_json IS NULL
             AND NOT EXISTS(SELECT 1 FROM zeek_hyper_file_edges f WHERE f.edge_id=e.id)
             AND NOT EXISTS(SELECT 1 FROM zeek_hyper_file_grants g WHERE g.edge_id=e.id)
         FROM zeek_hyper_dependencies e WHERE e.objective_id=? ORDER BY e.id",
        )?
        .query_map([goal], |r| {
            Ok(Edge {
                id: r.get(0)?,
                from: r.get(1)?,
                to: r.get(2)?,
                result: r.get(3)?,
                pending: r.get(4)?,
            })
        })?
        .collect::<rusqlite::Result<Vec<_>>>()?)
}

fn single<'a>(members: &'a Members, workspace: &str) -> Option<&'a Member> {
    let mut matching = members
        .values()
        .filter(|m| m.participant["workspace_id"] == workspace);
    let selected = matching.next()?;
    matching.next().is_none().then_some(selected)
}

fn designated(
    db: &Connection,
    policy: &Value,
    rule: &Value,
    from: &Member,
    to: &Member,
) -> Result<bool> {
    Ok(db.prepare_cached(
        "SELECT 1 FROM zeek_hyper_file_rules f
          JOIN zeek_hyper_inputs i ON i.id=f.input_id AND i.issuer_kind='user' AND i.objective_id=f.objective_id
          JOIN json_each(i.request_json,'$.file_handoffs') h ON h.key=f.ordinal
         WHERE f.id=? AND f.input_id=? AND f.origin_epoch=? AND f.status='active' AND f.version=?
           AND f.producer_epoch=? AND f.recipient_epoch=?
           AND f.producer_workspace_id=json_extract(h.value,'$.producer_workspace_id')
           AND f.recipient_workspace_id=json_extract(h.value,'$.recipient_workspace_id')
           AND f.path=json_extract(h.value,'$.path')
           AND f.required_result IS trim(json_extract(h.value,'$.required_result'))"
    )?.exists(params![field(rule,"id")?,field(policy,"source_input")?,field(policy,"database_epoch")?,
        rule["version"].as_i64(),from.workspace_epoch,to.workspace_epoch])?)
}

pub(super) fn options(
    db: &Connection,
    policy: &Value,
    members: &Members,
    reporters: &BTreeSet<&str>,
) -> Result<BTreeMap<String, OptionRow>> {
    let goal = field(policy, "objective_id")?;
    let rules = rules::list(db, goal, field(policy, "source_input")?)?;
    let edges = graph(db, goal)?;
    let mut offered = BTreeMap::new();
    for row in rules.iter().filter(|r| r["status"] == "active") {
        let Some(from) = single(members, field(row, "producer_workspace_id")?) else {
            continue;
        };
        let Some(to) = single(members, field(row, "recipient_workspace_id")?) else {
            continue;
        };
        if !to.unissued || !designated(db, policy, row, from, to)? {
            continue;
        }
        let file = copy(
            row,
            &[
                "path",
                "producer_workspace_id",
                "recipient_workspace_id",
                "required_result",
            ],
        );
        let purpose = file["required_result"]
            .as_str()
            .unwrap_or(field(&file, "path")?);
        let incoming = edges.iter().filter(|e| e.to == to.id());
        let mut matches = incoming.clone().filter(|e| {
            e.from == from.id() && (file["required_result"].is_null() || e.result == purpose)
        });
        let retained = matches.next().map(|e| e.id.clone());
        if matches.next().is_some()
            || rules.iter().any(|other| {
                other["id"] != row["id"]
                    && other["producer_workspace_id"] == row["producer_workspace_id"]
                    && other["recipient_workspace_id"] == row["recipient_workspace_id"]
                    && (other["required_result"].is_null()
                        || file["required_result"].is_null()
                        || other["required_result"] == purpose)
            })
        {
            continue;
        }
        let mut offer = |previous: Option<(&Edge, &Member)>| -> Result<()> {
            let replaced = previous.map(|(e, _)| e.id.clone());
            let id = digest(&json!([
                row["id"],
                from.id(),
                to.id(),
                purpose,
                replaced,
                retained
            ]));
            let mut prompt = json!({"id":id,"rule_id":row["id"],"file":file,"required_result":purpose,
                "supplier":from.prompt(),"recipient":to.prompt()});
            if let Some((_, old)) = previous {
                prompt["previous_supplier"] = old.prompt()
            }
            if let Some(ref kept) = retained {
                prompt["retained_edge_id"] = json!(kept)
            }
            let choice = OptionRow {
                prompt,
                rule: field(row, "id")?.to_owned(),
                version: row["version"].as_i64().ok_or_else(denied)?,
                supplier: from.id().to_owned(),
                recipient: to.id().to_owned(),
                previous: previous.map(|(_, m)| m.id().to_owned()),
                replaced,
                retained: retained.clone(),
                purpose: purpose.to_owned(),
            };
            if reporters.iter().any(|r| choice.involves(r)) {
                offered.insert(id, choice);
            }
            Ok(())
        };
        if retained.is_none() {
            offer(None)?
        }
        if file["required_result"].is_null() {
            continue;
        }
        for edge in incoming.filter(|e| e.from != from.id() && e.result == purpose && e.pending) {
            let Some(previous) = members.get(&edge.from) else {
                continue;
            };
            // A withdrawal still protects the original supplier from reassignment.
            if !rules.iter().any(|r| {
                r["producer_workspace_id"] == previous.participant["workspace_id"]
                    && r["recipient_workspace_id"] == to.participant["workspace_id"]
                    && (r["required_result"].is_null() || r["required_result"] == purpose)
            }) {
                offer(Some((edge, previous)))?;
            }
        }
    }
    Ok(offered)
}

#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct Change {
    option_id: String,
    source_number: usize,
}

pub(super) fn invalid_change() -> Error {
    invalid("invalid_dependency_change")
}

fn changed() -> Error {
    conflict("dependency_scope_changed")
}

/// All selected changes share the coordinator publication savepoint. Test
/// reachability on the proposed final graph, including combinations of edits.
fn acyclic(db: &Connection, goal: &str) -> Result<()> {
    if db
        .prepare_cached(
            "WITH RECURSIVE paths(a,b) AS (
             SELECT upstream,downstream FROM zeek_hyper_dependencies WHERE objective_id=?1
             UNION SELECT p.a,d.downstream FROM paths p
               JOIN zeek_hyper_dependencies d ON d.upstream=p.b AND d.objective_id=?1)
         SELECT 1 FROM paths WHERE a=b LIMIT 1",
        )?
        .exists([goal])?
    {
        return Err(conflict("dependency_cycle"));
    }
    Ok(())
}

pub(super) fn apply(
    db: &Connection,
    req: &Call,
    p: &Value,
    options: &Options,
    changes: &[Change],
) -> Result<Value> {
    let goal = field(p, "objective_id")?;
    let mut rules = BTreeSet::new();
    let mut removed = BTreeSet::new();
    let mut recipients = BTreeSet::new();
    let mut applied = vec![];
    for change in changes {
        let option = options
            .dependencies
            .get(&change.option_id)
            .ok_or_else(invalid_change)?;
        let source = report(p, change.source_number).ok_or_else(invalid_change)?;
        if !rules.insert(&option.rule) || !option.involves(field(source, "task_id")?) {
            return Err(invalid_change());
        }
        if let Some(old) = &option.replaced {
            if !removed.insert(old) {
                return Err(invalid_change());
            }
            if db.execute(
                "DELETE FROM zeek_hyper_dependencies WHERE id=? AND objective_id=? AND upstream=? AND downstream=?
                  AND required_result=? AND evidence_json IS NULL
                  AND NOT EXISTS(SELECT 1 FROM zeek_hyper_file_edges WHERE edge_id=?1)
                  AND NOT EXISTS(SELECT 1 FROM zeek_hyper_file_grants WHERE edge_id=?1)",
                params![old,goal,option.previous,option.recipient,option.purpose])? != 1 {
                return Err(changed());
            }
        }
        let edge = if let Some(kept) = &option.retained {
            if !db.prepare_cached("SELECT 1 FROM zeek_hyper_file_edges WHERE edge_id=? AND rule_id=? AND resolved=1")?
                .exists([kept,&option.rule])? { return Err(changed()) }
            kept.clone()
        } else {
            let id = new_id("edge");
            db.execute("INSERT INTO zeek_hyper_dependencies(id,objective_id,upstream,downstream,required_result)
                VALUES(?,?,?,?,?)",params![id,goal,option.supplier,option.recipient,option.purpose])?;
            db.execute(
                "INSERT INTO zeek_hyper_file_edges(rule_id,edge_id,resolved) VALUES(?,?,1)",
                [&option.rule, &id],
            )?;
            id
        };
        recipients.insert(&option.recipient);
        let mut receipt = json!({"edge_id":edge,"rule_id":option.rule,"required_result":option.purpose,
            "supplier":options.members[&option.supplier].participant,
            "recipient":options.members[&option.recipient].participant,
            "source_report_id":source["id"],"source_report":source});
        if let Some(previous) = &option.previous {
            receipt["previous_supplier"] = options.members[previous].participant.clone();
            receipt["previous_edge_id"] = json!(option.replaced);
        }
        applied.push(receipt);
    }
    acyclic(db, goal)?;
    for task in recipients {
        let state: String = db.query_row(
            "UPDATE zeek_hyper_work_items SET version=version+1,
               state=CASE WHEN EXISTS(SELECT 1 FROM zeek_hyper_dependencies WHERE downstream=?1
                         AND evidence_json IS NULL) THEN 'waiting_dependency' ELSE 'ready' END,
               ready_since=CASE WHEN EXISTS(SELECT 1 FROM zeek_hyper_dependencies WHERE downstream=?1
                         AND evidence_json IS NULL) THEN NULL ELSE ?2 END,
               detail_json=json_set(detail_json,'$.dependency_count',
                    (SELECT count(*) FROM zeek_hyper_dependencies WHERE downstream=?1))
             WHERE id=?1 AND objective_id=?3 AND run_id IS NULL AND management_state='managed'
               AND intent='active' AND state IN ('waiting_dependency','ready') RETURNING state",
            params![task,req.now,goal],|row|row.get(0)).optional()?.ok_or_else(changed)?;
        event(
            db,
            req,
            "hyper.dispatch.changed",
            json!({"objective_id":goal,"task_id":task,"state":state}),
        )?;
    }
    Ok(json!(applied))
}
