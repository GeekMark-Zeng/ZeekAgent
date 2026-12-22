//! Personal coordination preferences are distinct from user memories. Only
//! evidence from the original instruction and route may enter a new plan.
use super::*;
use crate::cursor::Signing;
use zeekagent_memory::explicit_preference;

struct Origin {
    epoch: String,
    model: Option<String>,
    fingerprint: Option<String>,
    proposed: bool,
    current: bool,
}

fn current_route(db: &Connection) -> Result<Option<(String, String)>> {
    if !db.query_row(
        "SELECT enabled FROM zeek_hyper_config WHERE id=1",
        [],
        |row| row.get::<_, bool>(0),
    )? {
        return Ok(None);
    }
    Ok(crate::hyper::coordinator(db)
        .ok()
        .flatten()
        .map(|(name, route)| (name, hex::encode(route.fingerprint()))))
}

fn origin(db: &Connection, item: &Value) -> Result<Origin> {
    let basis = &item["basis"];
    let mut query=db.prepare_cached("SELECT p.epoch,p.model_ref,p.fingerprint,p.proposed,p.content_digest,i.text
        FROM zeek_memory_origins p LEFT JOIN zeek_hyper_objectives o ON o.id=p.objective_id AND o.review_required=0
        LEFT JOIN zeek_hyper_conversations c ON c.id=o.conversation_id AND c.deleted_at IS NULL
        LEFT JOIN zeek_hyper_inputs i ON i.objective_id=o.id AND i.input_revision=p.input_revision
            AND i.id=p.input_id AND i.issuer_kind='user' AND c.id IS NOT NULL
        WHERE p.memory_id=? AND p.objective_id=? AND p.input_id=? AND p.input_revision=? AND p.input_digest=?")?;
    let mut rows = query.query(params![
        field(item, "id")?,
        basis["objective_id"].as_str(),
        basis["input_id"].as_str(),
        basis["input_revision"].as_i64(),
        basis["input_digest"].as_str()
    ])?;
    let Some(row) = rows.next()? else {
        return Ok(Origin {
            epoch: String::new(),
            model: None,
            fingerprint: None,
            proposed: false,
            current: false,
        });
    };
    let raw: Option<String> = row.get(5)?;
    let mut current = false;
    if let Some(raw) = raw {
        let start = basis["start_offset"].as_u64().unwrap_or(u64::MAX) as usize;
        let end = basis["end_offset"].as_u64().unwrap_or(0) as usize;
        current = digest(&json!(raw))? == basis["input_digest"]
            && start < end
            && end <= raw.chars().count()
            && digest(&item["content"])? == row.get::<_, String>(4)?;
        if basis["strength"] == "user_statement" {
            current &= explicit_preference(&raw).is_some_and(|matched| {
                matched.start == start && matched.end == end && item["content"] == matched.content
            });
        }
        if let Some(report) = basis.get("report") {
            current &= available_report(db, report, basis)?;
        }
    }
    Ok(Origin {
        epoch: row.get(0)?,
        model: row.get(1)?,
        fingerprint: row.get(2)?,
        proposed: row.get(3)?,
        current,
    })
}

fn available_report(db: &Connection, report: &Value, basis: &Value) -> Result<bool> {
    let raw: Option<String> = db
        .query_row(
            "SELECT r.detail_json FROM zeek_hyper_workspace_reports r
        JOIN zeek_runs run ON run.id=r.run_id AND run.generation=r.generation
        JOIN zeek_sessions s ON s.id=run.session_id AND s.deleted_at IS NULL
        JOIN zeek_workspaces w ON w.id=s.workspace_id AND w.deleted_at IS NULL
        WHERE r.id=? AND r.work_item_id=? AND r.run_id=? AND r.generation=? AND r.kind=?
          AND s.id=? AND w.id=? AND r.objective_id=?",
            params![
                report["id"].as_str(),
                report["task_id"].as_str(),
                report["run_id"].as_str(),
                report["generation"].as_i64(),
                report["kind"].as_str(),
                report["session_id"].as_str(),
                report["workspace_id"].as_str(),
                basis["objective_id"].as_str()
            ],
            |r| r.get(0),
        )
        .optional()?;
    let Some(raw) = raw else { return Ok(false) };
    let detail: Value = serde_json::from_str(&raw)?;
    Ok(detail["version"] == report["version"] && digest(&detail)? == report["digest"])
}

fn attach(
    db: &Connection,
    req: &Call,
    item: &Value,
    route: Option<(String, String)>,
) -> Result<()> {
    let basis = &item["basis"];
    let (name, binding) = route.unzip();
    db.execute(
        "INSERT INTO zeek_memory_origins(memory_id,epoch,input_id,objective_id,input_revision,
        input_digest,content_digest,model_ref,fingerprint,proposed) VALUES(?,?,?,?,?,?,?,?,?,?)",
        params![
            field(item, "id")?,
            req.epoch,
            field(basis, "input_id")?,
            field(basis, "objective_id")?,
            basis["input_revision"].as_i64(),
            field(basis, "input_digest")?,
            digest(&item["content"])?,
            name,
            binding,
            basis["strength"] == "inferred_experience"
        ],
    )?;
    Ok(())
}

pub fn remember_preference(db: &Connection, req: &Call, input_id: &str) -> Result<Option<Value>> {
    checked(db, req)?;
    if db.is_autocommit() {
        return Err(conflict());
    }
    let (goal, revision, text, config): (String, i64, String, i64) = db
        .query_row(
            "SELECT i.objective_id,i.input_revision,i.text,h.version FROM zeek_hyper_inputs i
            JOIN zeek_hyper_objectives o ON o.id=i.objective_id AND o.review_required=0
            JOIN zeek_hyper_conversations c ON c.id=o.conversation_id AND c.deleted_at IS NULL
            JOIN zeek_hyper_config h ON h.id=1
            WHERE i.id=? AND i.issuer_kind='user' AND json_extract(i.request_json,'$.text')=i.text",
            [input_id],
            |r| Ok((r.get(0)?, r.get(1)?, r.get(2)?, r.get(3)?)),
        )
        .optional()?
        .ok_or_else(denied)?;
    let Some(preference) = explicit_preference(&text) else {
        return Ok(None);
    };
    if db
        .prepare_cached("SELECT 1 FROM zeek_memory_origins WHERE input_id=? AND objective_id=?")?
        .exists(params![input_id, goal])?
    {
        return Ok(None);
    }
    let scope = Scope::coordination(db)?;
    let route = current_route(db)?;
    let basis = json!({"objective_id":goal,"input_id":input_id,"input_revision":revision,
        "input_digest":digest(&json!(text))?,"start_offset":preference.start,"end_offset":preference.end,
        "strength":"user_statement","policy_revision":route.as_ref().map(|_|config)});
    let mut item = facts::initial(
        req,
        &scope,
        &json!({"content":preference.content,"category":"preference"}),
        json!([input_id]),
        digest(&basis)?,
    );
    item["basis"] = basis;
    item["source_available"] = json!(true);
    facts::publish(db, req, &scope, &item, facts::Intent::Manual)?;
    attach(db, req, &item, route)?;
    Ok(Some(item))
}

// References never carry preference text. The policy version belongs to
// the original instruction and must survive later configuration changes.
fn preference_source(item: &Value) -> Result<Value> {
    let basis = &item["basis"];
    let positive = |key: &str| basis[key].as_i64().filter(|n| *n > 0).ok_or_else(conflict);
    Ok(json!({
        "kind":"memory","resource_id":field(item,"id")?,
        "version":facts::version(item)?,"digest":digest(&item["content"])?,
        "input_id":field(basis,"input_id")?,"input_revision":positive("input_revision")?,
        "input_digest":field(basis,"input_digest")?,"policy_revision":positive("policy_revision")?,
        "included":true,"retrieval_method":"keyword"
    }))
}

pub(crate) fn preference_sources(items: &[Value]) -> Result<Vec<Value>> {
    items.iter().map(preference_source).collect()
}

pub(crate) fn preference_available(
    db: &Connection,
    epoch: &str,
    decision: &Value,
    source: &Value,
) -> Result<bool> {
    let id = field(source, "resource_id")?;
    let (_, item) = match facts::current(db, id, true, false) {
        Ok(item) => item,
        Err(error) if matches!(error.status, 403 | 404) => return Ok(false),
        Err(error) => return Err(error),
    };
    if item["status"] != "active" || item["version"] != source["version"] {
        return Ok(false);
    }
    let context = origin(db, &item)?;
    Ok(context.current
        && !context.proposed
        && context.epoch == epoch
        && context
            .model
            .as_deref()
            .is_some_and(|v| decision["model_ref"] == v)
        && context
            .fingerprint
            .is_some_and(|v| decision["endpoint_ref"] == format!("sha256:{v}"))
        && preference_source(&item)? == *source)
}

/// A model binding change, correction or source withdrawal invalidates reuse.
pub fn coordination(
    db: &Connection,
    query: &str,
    payload: &Value,
    requested: usize,
) -> Result<Vec<Value>> {
    let limit = recall::limit(db, requested)?;
    if limit == 0 {
        return Ok(vec![]);
    }
    let Some((model, binding)) = current_route(db)? else {
        return Ok(vec![]);
    };
    if payload["model_ref"] != model || payload["fingerprint"] != binding {
        return Ok(vec![]);
    }
    let epoch = Signing::load(db)?.epoch;
    let scope = Scope::coordination(db)?;
    let mut output = vec![];
    for (item, _) in recall::ranked(db, query, &[scope], usize::MAX, false)? {
        let origin = origin(db, &item)?;
        if !origin.current
            || origin.proposed
            || origin.epoch != epoch
            || origin.model.as_ref() != Some(&model)
            || origin.fingerprint.as_ref() != Some(&binding)
            || item["basis"]["strength"] == "inferred_experience"
        {
            continue;
        }
        output.push(item);
        if output.len() == limit {
            break;
        }
    }
    Ok(output)
}

pub(super) fn read(db: &Connection, req: &Call) -> Result<Reply> {
    checked(db, req)?;
    if req.operation == "getHyperMemory" {
        let (_, mut item) = facts::current(
            db,
            req.parameter("memory_id").ok_or_else(Error::missing)?,
            true,
            false,
        )?;
        item["source_available"] = json!(origin(db, &item)?.current);
        let version = facts::version(&item)?;
        return Ok(Reply::json(200, item).version(version));
    }
    let owner = user(db)?;
    let signing = Signing::load(db)?;
    let limit = req
        .query
        .get("limit")
        .map(|s| {
            s.parse::<usize>()
                .ok()
                .filter(|v| (1..=200).contains(v))
                .ok_or_else(|| invalid("Invalid page limit."))
        })
        .transpose()?
        .unwrap_or(50);
    let before = if let Some(cursor) = req.query.get("cursor") {
        let value = signing.verify(cursor, conflict)?;
        if value["epoch"] != signing.epoch || value["owner"] != owner {
            return Err(conflict());
        }
        value["hyper_memory"]
            .as_i64()
            .filter(|v| *v > 0)
            .ok_or_else(conflict)?
    } else {
        i64::MAX
    };
    let mut q = db.prepare_cached(
        "SELECT ordinal,id FROM zeek_memory_catalog WHERE scope='coordination'
        AND scope_id=? AND deleted=0 AND ordinal<? ORDER BY ordinal DESC",
    )?;
    let mut rows = q.query(params![owner, before])?;
    let mut items = vec![];
    let mut marker = 0;
    let mut next = None;
    while let Some(row) = rows.next()? {
        let key: String = row.get(1)?;
        let (_, mut item) = match facts::current(db, &key, true, false) {
            Ok(v) => v,
            Err(e) if e.status == 404 => continue,
            Err(e) => return Err(e),
        };
        if items.len() == limit {
            next =
                Some(signing.sign(
                    &json!({"v":1,"epoch":signing.epoch,"owner":owner,"hyper_memory":marker}),
                )?);
            break;
        }
        item["source_available"] = json!(origin(db, &item)?.current);
        items.push(item);
        marker = row.get::<_, i64>(0)?;
    }
    Ok(Reply::json(
        200,
        json!({"database_epoch":signing.epoch,"items":items,"next_cursor":next}),
    ))
}

pub(super) fn change(db: &Connection, req: &Call) -> Result<Reply> {
    let revise = req.operation == "reviseHyperMemory";
    let forget = req.operation == "forgetHyperMemory";
    validate_api(
        if revise {
            "CoordinationMemoryRevision"
        } else {
            "HyperEpochRequest"
        },
        &req.body,
    )?;
    if req.body["database_epoch"] != req.epoch {
        return Err(conflict());
    }
    let id = req.parameter("memory_id").ok_or_else(Error::missing)?;
    let (scope, mut item) = facts::current(db, id, true, true)?;
    facts::expected(req, &item)?;
    let old = origin(db, &item)?;
    if !forget && (!old.current || old.epoch != req.epoch) {
        return Err(conflict());
    }
    let candidate = current_route(db)?.filter(|(model, binding)| {
        old.model.as_ref() == Some(model) && old.fingerprint.as_ref() == Some(binding)
    });
    facts::advance(req, &mut item)?;
    if forget {
        item["status"] = json!("superseded");
        facts::publish(db, req, &scope, &item, facts::Intent::Forget)?;
    } else if revise {
        if old.proposed || item["status"] != "active" {
            return Err(stale());
        }
        let content = field(&req.body, "content")?.trim();
        item["status"] = json!("superseded");
        facts::publish(db, req, &scope, &item, facts::Intent::Retire)?;
        item["supersedes"] = json!(id);
        item["id"] = json!(new_id("memory"));
        item["version"] = json!(1);
        item["created_at"] = json!(req.now);
        item["status"] = json!("active");
        item["basis"]["strength"] = json!("user_correction");
        item["content"] = json!(content);
        item["source_digest"] = json!(digest(
            &json!({"previous":id,"revision":req.version,"content":content,
            "intent":item["id"]})
        )?);
        facts::publish(db, req, &scope, &item, facts::Intent::Manual)?;
        attach(db, req, &item, candidate)?;
    } else {
        if !old.proposed
            || item["basis"]["strength"] != "inferred_experience"
            || item["status"] != "active"
        {
            return Err(stale());
        }
        item["basis"]["strength"] = json!("confirmed_experience");
        facts::publish(db, req, &scope, &item, facts::Intent::Manual)?;
        let (model, digest) = candidate.unzip();
        db.execute(
            "UPDATE zeek_memory_origins SET proposed=0,model_ref=?,fingerprint=? WHERE memory_id=?",
            params![model, digest, id],
        )?;
    }
    let receipt =
        json!({"id":item["id"],"version":item["version"],"supersedes":item["supersedes"]});
    Ok(Reply::json(200, receipt).version(facts::version(&item)?))
}
